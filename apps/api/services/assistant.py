# 工作台问答只读当前授权快照。客户端不能传项目事实、来源或指定模型。
# 先提交幂等占位，再无锁等待建议；问题、答案及会话令牌均不落库。
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal
from uuid import UUID

from apps.api.domain import skill_points
from apps.api.domain.clauses import TABLES
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import ASK, Online, Point, QuestionContext
from apps.api.domain.records import Database, Project, Transaction
from apps.api.domain.tenders import Clause, Tender
from apps.api.domain.workflow import Stage
from apps.api.services import projects
from apps.api.services.access import bound_file
from apps.api.services.audit import scoped
from apps.api.services.outbound import ModelError, Run, Scope
from apps.api.services.screening import Screening, bind
from apps.api.services.sessions import Session, Sessions
from apps.api.services.settings import effective
from apps.api.services.tender_state import port

LABEL = "AI 建议，请以原文和规则校验为准"
OFFLINE = "当前为离线模式，请先查看项目原文和规则提示。"


@dataclass(frozen=True)
class Source:
    ref: str
    anchorId: str
    page: int
    table: str


@dataclass(frozen=True)
class Answer:
    id: int
    revision: int
    stage: int
    mode: Literal["online", "offline"]
    label: str
    answer: str
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class Question:
    project: int
    revision: int
    stage: int
    request: UUID
    message: str


def _read(tx: Transaction, q: Question) -> tuple[Project, Tender]:
    project = tx.project(q.project, True)
    if project.id != q.project or project.status not in {"drafting", "review"}:
        raise BusinessError(Code.DENIED)
    if project.revision != q.revision:
        raise BusinessError(Code.STALE)
    projects.require(tx, project, q.stage)
    state = port(tx).tender(q.project, True)
    published = q.stage == 6 and project.states[-1] == Stage.CONFIRMED
    if not state or state.project != q.project or state.revision != q.revision - int(published):
        raise BusinessError(Code.STALE)
    if state.status != "ready" or not state.package or not state.documents:
        raise BusinessError(Code.STAGE)
    if sum(package.ref == state.package for package in state.packages) != 1:
        raise BusinessError(Code.DENIED)
    for doc in state.documents:
        bound_file(tx, doc.file_id, doc.file_revision)
    return project, state


def _context(
    project: Project, state: Tender, q: Question
) -> tuple[QuestionContext, tuple[Source, ...], tuple[Point, ...]]:
    pages = {doc.id: doc.pages for doc in state.documents}
    eligible: list[Clause] = []
    stage = q.stage
    seen: set[str] = set()
    for row in state.clauses:
        line = row.line
        if line.package not in ("", state.package) or row.document not in pages:
            raise BusinessError(Code.DENIED)
        if row.table not in TABLES or row.id in seen or row.id != f"d{row.document}-{line.ref}":
            raise BusinessError(Code.STALE)
        seen.add(row.id)
        if line.uncertain or not line.bbox or not line.page or line.page > pages[row.document]:
            continue
        if (
            state.revision == project.revision
            and line.page > 0
            and re.fullmatch(r"d[1-9]\d*-[1-9]\d*", row.id)
        ):
            eligible.append(row)
    rows = skill_points.related(eligible, q.message, stage)
    refs = tuple(
        Source(f"s{i}", row.id, row.line.page, row.table)
        for i, row in enumerate(rows, 1)
        if row.line.page is not None
    )
    facts = (
        f"state:{project.states[stage - 1]}",
        f"clauses:{len(seen)}",
        f"confirmed:{sum(c.confirmed for c in state.clauses)}",
        f"critical:{sum(c.critical for c in state.clauses)}",
    )
    return (
        QuestionContext(stage, facts, tuple(item.ref for item in refs)),
        refs,
        skill_points.questions(rows),
    )


def _reserve(
    db: Database,
    sessions: Sessions,
    session: Session,
    q: Question,
    online: Online | None,
    screening: Screening | None,
) -> tuple[Run, QuestionContext, tuple[Source, ...], tuple[Point, ...]]:
    fingerprint = sha256(
        f"{ASK}:{q.project}:{q.revision}:{q.stage}:{q.message}".encode()
    ).hexdigest()

    def verify(tx: Transaction) -> None:
        if _read(tx, q) != initial:
            raise BusinessError(Code.STALE)
        sessions.check(session)

    with scoped(db, session.actor) as tx:
        if tx.before(q.request, fingerprint) is not None:
            raise BusinessError(Code.DUPLICATE)
        mode = tx.settings(lock=True)
        initial = _read(tx, q)
        sessions.check(session)
        enabled = None if mode.offline else online
        if enabled is not None and screening is None:
            raise BusinessError(Code.OFFLINE)
        tx.receipt(q.request, fingerprint, {"id": q.project, "revision": q.revision})
        scope = Scope(db, session.actor, q.project, q.revision, q.stage, verify)
        run = Run(scope, enabled, mode, effective(mode, enabled.model) if enabled else "")
        tx.log(q.request, "项目问答", f"项目/{q.project}", "已受理" if enabled else "离线")
    project, state = initial
    run, state = bind(run, screening, project, state)
    context, refs, points = _context(project, state, q)
    return run, context, refs, points


def _answer(
    run: Run,
    q: Question,
    context: QuestionContext,
    refs: tuple[Source, ...],
    points: tuple[Point, ...],
) -> Answer:
    if run.online is None:
        return Answer(q.project, q.revision, q.stage, "offline", "离线模式", OFFLINE, ())
    text = run.call(ASK, 1, lambda client: client.ask(q.message, context), points=points)
    if (
        type(text) is not str
        or not 1 <= len(text.strip()) <= 2000
        or re.search(r"(?i)https?://|[<>]|\x00|Bearer\s|sk-[a-z0-9_-]{8,}", text)
    ):
        raise ModelError(Code.BAD)
    return Answer(q.project, q.revision, q.stage, "online", LABEL, text.strip(), refs)


def ask(
    db: Database,
    sessions: Sessions,
    session: Session,
    q: Question,
    online: Online | None,
    screening: Screening | None = None,
) -> Answer:
    """按会话和已开放阶段返回纯文本建议。拒绝重放、失效权限和未完整记账的结果。"""
    try:
        if not 1 <= len(q.message.strip()) <= 1000 or "\x00" in q.message:
            raise BusinessError(Code.BAD)
        run, context, refs, points = _reserve(db, sessions, session, q, online, screening)
        response = _answer(run, q, context, refs, points)
        if run.online is not None:
            with scoped(db, session.actor) as tx:
                run.check_mode(tx)
                run.scope.verify(tx)
                tx.log(q.request, "项目问答", f"项目/{q.project}", "成功")
        sessions.check(session)
        return response
    except BusinessError as exc:
        if exc.code == Code.SESSION:
            raise
        result = "失败" if exc.code in {Code.OFFLINE, Code.BUSY} else "已拒绝"
        with scoped(db, session.actor) as tx:
            tx.log(q.request, "项目问答", "项目", result)
        raise
