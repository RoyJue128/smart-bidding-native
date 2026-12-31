# 持久化大纲与逐章建议任务，按原发起人隔离执行与续租。
# 锁外调用受控技能，发布前再次核验输入和原租约，绝不写人工正文。
import logging
from dataclasses import dataclass, replace
from uuid import UUID, uuid4

from apps.api.domain import skill_points
from apps.api.domain.authoring import Author, Book
from apps.api.domain.coverage import validate
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Embedder, Vector
from apps.api.domain.matches import Evidence
from apps.api.domain.online import Online
from apps.api.domain.operations import owner
from apps.api.domain.planning import category, combine, mapping
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.tenders import Tender
from apps.api.domain.versions import check_version
from apps.api.domain.workflow import Actor
from apps.api.domain.writing import brief, inspect_draft, suggestion
from apps.api.services import outline, sections
from apps.api.services.audit import change, scoped
from apps.api.services.author_state import (
    DRAFT,
    PLAN,
    TASKS,
    Context,
    active,
    job_input,
    load,
    pair,
    port,
    save,
    update,
)
from apps.api.services.catalog import library, version
from apps.api.services.jobs import publishable
from apps.api.services.library_lease import LeaseLost, LeaseWatch
from apps.api.services.match_state import bindings, evidence
from apps.api.services.outbound import Run, Scope, failure_message
from apps.api.services.retrieval import embed
from apps.api.services.screening import Screening, protected
from apps.api.services.skill_calls import Writing

_LOG = logging.getLogger(__name__)
_MAX_HISTORY = 3
_TOPICS = {
    "general": "综合响应",
    "technical": "技术方案",
    "business": "商务条款",
    "qualification": "资质业绩",
    "pricing": "报价说明",
    "service": "服务方案",
}


@dataclass(frozen=True)
class Tools:
    author: Author | None
    embedder: Embedder | None
    online: Online | None = None
    screening: Screening | None = None


@dataclass(frozen=True)
class Claim:
    id: int
    lease: int
    book: Book


def _draft(ctx: Context, target: str, expected: int) -> Book:
    book = sections.opened(ctx)
    if book.task:
        raise BusinessError(Code.JOB)
    node, section = pair(book, target)
    check_version(section, expected)
    if node.mode != "text":
        raise BusinessError(Code.BAD)
    return replace(book, task=DRAFT, target=target)


def enqueue(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    target: str = "",
    expected: int = 0,
) -> Receipt:
    """按人工发起动作返回已排队任务号。旧版、不可编辑章节或任务冲突拒绝。"""
    stage = 4 if target else 3

    def perform(tx: Transaction) -> Receipt:
        ctx = load(tx, project, revision, stage)
        book = _draft(ctx, target, expected) if target else outline.seed(ctx)
        states = ctx.states if target else active(ctx, 3)
        saved = save(ctx, book, states, request)
        if not saved.job:
            raise BusinessError(Code.JOB)
        job = tx.job(saved.job, True)
        if (
            job.status != "queued"
            or job.kind != book.task
            or not job.current
            or job.project != project
        ):
            raise BusinessError(Code.JOB)
        if owner(tx, saved.job) != actor:
            raise BusinessError(Code.DENIED)
        return {"id": project, "revision": saved.revision, "job": saved.job}

    return change(
        db,
        actor,
        request,
        "生成章节建议" if target else "规划大纲",
        f"项目/{project}",
        [revision, target, expected],
        perform,
    )


def _claim(db: Database, viewer: Actor, identifier: int) -> tuple[Actor, Claim] | None:
    with scoped(db, viewer) as tx:
        job = tx.job(identifier)
        if job.status != "queued" or job.kind not in TASKS or not job.current:
            return None
        actor = owner(tx, identifier)
    with scoped(db, actor) as tx:
        if tx.job(identifier, True) != job or owner(tx, identifier) != actor:
            return None
        _, book = job_input(tx, job)
        tx.transition(job, "running", "正在核对授权依据", max(10, job.progress))
        tx.log(uuid4(), "领取编写任务", f"任务/{identifier}", "成功")
        return actor, Claim(identifier, job.revision + 1, book)


def _check(tx: Transaction, claim: Claim) -> Context:
    job = tx.job(claim.id, True)
    if not publishable(job, claim.lease) or owner(tx, claim.id) != tx.actor:
        raise LeaseLost()
    ctx, book = job_input(tx, job)
    if book != claim.book:
        raise LeaseLost()
    return ctx


def _monitor(db: Database, actor: Actor, claim: Claim) -> LeaseWatch:
    def renew() -> None:
        with scoped(db, actor) as tx:
            port(tx).renew_authoring_job(claim.id, claim.lease)

    return LeaseWatch(renew)


def _history(ctx: Context, keyword: str, vector: Vector) -> tuple[Evidence, ...]:
    result: list[Evidence] = []
    hits = ctx.tx.match_search(
        ctx.matched.project, ctx.matched.revision, "history", keyword, vector, _MAX_HISTORY
    )
    for hit in hits[:_MAX_HISTORY]:
        if hit.kind != "history":
            raise BusinessError(Code.DENIED)
        entry = version(library(ctx.tx), hit.kind, hit.id, hit.revision)
        if not 0 <= hit.index < len(entry.blocks):
            raise BusinessError(Code.STALE)
        ref = Evidence("history", hit.id, hit.revision, entry.blocks[hit.index].page)
        evidence(ctx.source, ref)
        if ref not in result:
            result.append(ref)
    return tuple(result)


def _route(db: Database, actor: Actor, tools: Tools, claim: Claim) -> tuple[Tools, Run]:
    book = claim.book
    stage = 3 if book.task == PLAN else 4
    scope = Scope(
        db,
        actor,
        book.project,
        book.revision,
        stage,
        lambda tx: _check(tx, claim),
        claim.id,
        claim.lease,
    )
    run = Run.start(scope, tools.online)
    if run.online and tools.author:
        part = 1 if stage == 3 else [s.id for s in book.sections].index(book.target) + 1
        tools = replace(tools, author=Writing(run, tools.author, part))
    return tools, run


def _protect(tools: Tools, author: Author, ctx: Context) -> tuple[Author, Tender]:
    if not isinstance(author, Writing):
        return author, ctx.source.tender
    tender, names = protected(tools.screening, ctx.source.project, ctx.source.tender)
    return replace(author, run=replace(author.run, private_names=names)), tender


def _run(db: Database, actor: Actor, tools: Tools, claim: Claim, watch: LeaseWatch) -> Book:
    author = tools.author
    if author is None:
        raise BusinessError(Code.OFFLINE)
    book = claim.book
    if book.task == PLAN:
        with scoped(db, actor) as tx:
            ctx = _check(tx, claim)
        author, tender = _protect(tools, author, ctx)
        scope = mapping(book, tender, ctx.matched, ctx.assets)
        watch.check()
        if isinstance(author, Writing):
            author = replace(author, points=skill_points.plan(book, tender, scope))
        items = author.plan(scope.roots, scope.scores)
        updated = combine(book, scope, items)
        validate(updated.nodes, updated.nodes, ctx.fixed, ctx.scores, ctx.assets, True)
        return updated
    node, section = pair(book, book.target)
    keyword = _TOPICS[category(node.title)]
    vector = embed(tools.embedder, keyword) if tools.embedder else ()
    with scoped(db, actor) as tx:
        ctx = _check(tx, claim)
        history = _history(ctx, keyword, vector) if vector else ()
        info = brief(node, ctx.matched, history)
        if isinstance(author, Writing):
            if not set(node.assets) <= set(ctx.assets):
                raise BusinessError(Code.STALE)
            selected = {ref.id for ref in node.assets}
            materials = tuple(m for m in ctx.matched.materials if m.id in selected)
            entries = bindings(ctx.source, materials, lock=False)
    author, tender = _protect(tools, author, ctx)
    if isinstance(author, Writing):
        points = skill_points.chapter(node, tender, ctx.matched, entries)
        info = replace(info, scores=tuple(p.ref for p in points if p.kind == "requirement"))
        author = replace(author, points=points)
    watch.check()
    value, issues = inspect_draft(
        author.draft(info),
        info,
        tender,
        node=node if isinstance(author, Writing) else None,
    )
    watch.check()
    hints = author.scan(issues) if issues else ()
    return update(book, suggestion(section, value, history, issues, hints))


def _publish(
    db: Database,
    actor: Actor,
    claim: Claim,
    result: Book | None,
    run: Run | None = None,
    failure: str = "",
) -> None:
    with scoped(db, actor) as tx:
        if run:
            run.check_mode(tx)
        ctx = _check(tx, claim)
        job = tx.job(claim.id, True)
        if result is None:
            tx.transition(
                job, "failed", failure or "请核对目录、材料和本机技能后重试。", job.progress
            )
            tx.log(uuid4(), "编写建议", f"任务/{job.id}", "失败")
            return
        if result.task == DRAFT:
            _, section = pair(result, result.target)
            for ref in section.history:
                evidence(ctx.source, ref, lock=True)
        save(ctx, result, ctx.states, publish=True)
        tx.transition(job, "succeeded", "编写建议已生成，请复核。", 100)
        tx.log(uuid4(), "编写建议", f"任务/{job.id}", "成功")


def dispatch(db: Database, viewer: Actor, tools: Tools, identifier: int) -> None:
    """通知已有编写任务，由有效发起人领取。异常写脱敏状态，失租不发布，无返回。"""
    try:
        acquired = _claim(db, viewer, identifier)
        if not acquired:
            return
        actor, claim = acquired
        try:
            with _monitor(db, actor, claim) as watch:
                tools, run = _route(db, actor, tools, claim)
                result = _run(db, actor, tools, claim, watch)
            _publish(db, actor, claim, result, run)
        except LeaseLost:
            raise
        except Exception as error:
            _publish(db, actor, claim, None, failure=failure_message(error))
            raise
    except Exception:
        _LOG.warning('{"event":"authoring_not_published"}')
