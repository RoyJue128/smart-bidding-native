# 将章节、当前选包与阶段二已确认版本绑定，封装读写、重新核验及阶段门禁。
# 不信任客户端给出的组织、证据、核算金额或技能执行结果。
import json
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from uuid import UUID

from apps.api.domain.authoring import Authoring, Book, Node, Section
from apps.api.domain.certificates import warnings
from apps.api.domain.coverage import Coverage, coverage, skeleton
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Evidence, Matching
from apps.api.domain.records import Job, Transaction
from apps.api.domain.scoring import performance
from apps.api.domain.versions import after_authoring_change
from apps.api.domain.workflow import Stage, States, authorize, reopen, start
from apps.api.services import match_state

PLAN = "outline_plan"
DRAFT = "chapter_draft"
TASKS = (PLAN, DRAFT)


@dataclass(frozen=True)
class Context:
    tx: Authoring
    source: match_state.Context
    matched: Matching
    basis: str
    fixed: tuple[Node, ...]
    scores: tuple[str, ...]
    assets: tuple[Evidence, ...]
    book: Book | None

    @property
    def states(self) -> States:
        """从已授权项目返回完整阶段状态，不执行查询。"""
        return self.source.project.states


def port(tx: Transaction) -> Authoring:
    """获取有版本保证的仓储，缺少任一端口抛 OFFLINE。"""
    if not isinstance(tx, Authoring):
        raise BusinessError(Code.OFFLINE)
    return tx


def _assets(source: match_state.Context, matched: Matching) -> tuple[Evidence, ...]:
    selected = match_state.bindings(source, matched.materials, lock=False)
    valid = performance(matched.materials, selected, source.end, source.rules).valid
    result: list[Evidence] = []
    for item in matched.materials:
        entry = selected[item.id]
        if item.purpose == "contract" and not any(
            f.name == "code" and f.value.strip().upper() in valid for f in entry.fields
        ):
            continue
        if entry.category in {"qualification", "company"} and (
            not source.end
            or warnings(entry, source.rules, source.end)[0] not in {"valid", "expiring"}
        ):
            continue
        pages = sorted({f.page for f in entry.fields if f.value})
        for page in pages:
            ref = Evidence("asset", item.id, item.revision, page)
            if 1 <= page <= entry.pages:
                result.append(ref)
    return tuple(result)


def _basis(matched: Matching) -> str:
    # 数据库仅推进版本和任务号时，人工正文仍有同一上游依据。
    facts = replace(matched, revision=0, job=None)
    return sha256(
        json.dumps(
            asdict(facts, dict_factory=match_state.snapshot_fields), sort_keys=True, allow_nan=False
        ).encode()
    ).hexdigest()


def load(
    unit: Transaction, identifier: int, revision: int | None, stage: int, *, lock: bool = True
) -> Context:
    """按成员授权、项目版本和目标阶段读取已确认来源。旧版、跨包和缺确认拒绝。"""
    tx = port(unit)
    source = match_state.load(tx, identifier, revision, None, lock=lock)
    authorize(source.project.states, stage)
    matched = match_state.current(source, lock=lock)
    if matched.status != "confirmed":
        raise BusinessError(Code.STAGE)
    book = tx.authoring(identifier, lock)
    if book and (book.project != identifier or book.package != source.tender.package):
        raise BusinessError(Code.DENIED)
    scores = tuple(dict.fromkeys(c.id for c in source.tender.clauses if c.table == "scoring"))
    return Context(
        tx,
        source,
        matched,
        _basis(matched),
        skeleton(source.tender),
        scores,
        _assets(source, matched),
        book,
    )


def fresh(ctx: Context, book: Book) -> bool:
    """检查上游摘要、版本及选材，返回本版是否可用。"""
    allowed = set(ctx.assets)
    return (
        book.revision == ctx.source.project.revision
        and book.basis == ctx.basis
        and all(set(n.assets) <= allowed for n in book.nodes)
    )


def current(ctx: Context) -> Book:
    """读取已验证的大纲，缺失或版本不符抛 AUTHORING 或 STALE。"""
    if not ctx.book:
        raise BusinessError(Code.AUTHORING)
    if not fresh(ctx, ctx.book):
        raise BusinessError(Code.STALE)
    return ctx.book


def report(ctx: Context, nodes: tuple[Node, ...]) -> Coverage:
    """返回相对当前法定目录及评分来源的唯一覆盖结果。"""
    return coverage(nodes, ctx.fixed, ctx.scores)


def active(ctx: Context, number: int, *, changed: bool = True) -> States:
    """返回人工开始或修改后的状态。变更将下游置为待核，越级拒绝。"""
    if ctx.states[number - 1] in (Stage.OPEN, Stage.REVIEW):
        return start(ctx.states, number, human=True)
    if changed and ctx.states[number - 1] is Stage.CONFIRMED:
        return after_authoring_change(ctx.states, number)
    if changed:
        return reopen(ctx.states, number)
    return ctx.states


def pair(book: Book, identifier: str) -> tuple[Node, Section]:
    """从当前授权快照定位章节与内容。缺失或错位拒绝。"""
    for node, section in zip(book.nodes, book.sections, strict=True):
        if node.id == identifier == section.id:
            return node, section
    raise BusinessError(Code.DENIED)


def update(book: Book, section: Section) -> Book:
    """把校验后的单章写入新快照。未找到章节抛 DENIED。"""
    pair(book, section.id)
    return replace(
        book, sections=tuple(section if s.id == section.id else s for s in book.sections)
    )


def save(
    ctx: Context, book: Book, states: States, request: UUID | None = None, *, publish: bool = False
) -> Book:
    """同事务更新项目和大纲，返回实际版本。仅有效租约允许同版发布，落库不符即回滚。"""
    if publish:
        expected = replace(book, task="", target="")
    elif request is not None:
        expected = replace(book, revision=ctx.source.project.revision + 1, job=None)
    else:
        expected = replace(
            book, revision=ctx.source.project.revision + 1, task="", target="", job=None
        )
    result = ctx.tx.save_authoring(expected, states, request)
    if request is not None:
        if not result.job:
            raise BusinessError(Code.JOB)
        expected = replace(expected, job=result.job)
    if result != expected:
        raise BusinessError(Code.STALE)
    actual = load(ctx.tx, book.project, result.revision, 3, lock=False)
    if actual.basis != ctx.basis or actual.states != states or actual.book != result:
        raise BusinessError(Code.STALE)
    return result


def require_book(unit: Transaction, project: int, revision: int, stage: int) -> None:
    """供页面、助手和操作入口复用。进入正文或排版前拒绝失效大纲和旧内容。"""
    if stage < 4:
        return
    ctx = load(unit, project, revision, stage, lock=False)
    book = current(ctx)
    if book.task == PLAN or not report(ctx, book.nodes).ready:
        raise BusinessError(Code.STAGE)
    if stage >= 5 and (book.task or not all(s.confirmed for s in book.sections)):
        raise BusinessError(Code.STAGE)


def job_input(tx: Transaction, job: Job) -> tuple[Context, Book]:
    """锁定任务对应的确认输入，返回当前上下文。过期或已由编辑取代则拒绝。"""
    if not job.project or job.kind not in TASKS or not job.current:
        raise BusinessError(Code.JOB)
    ctx = load(tx, job.project, None, 3 if job.kind == PLAN else 4)
    book = current(ctx)
    if book.job != job.id or job.kind != book.task or tx.job(job.id, True) != job:
        raise BusinessError(Code.STALE)
    return ctx, book
