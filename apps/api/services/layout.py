# 审核排版使用同一组织、项目、标包及已确认版本。人工确认、草稿和终审共用证明门禁。
# 只保留授权快照，文件读取和文档计算在事务外进行。
from dataclasses import asdict, dataclass, replace
from uuid import UUID

from apps.api.domain.assembly import (
    adjustment,
    initial,
    layout_states,
    required_fonts,
    segments,
    styles,
)
from apps.api.domain.authoring import Book
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import (
    LAYOUT_JOB,
    Layout,
    Layouts,
    Segment,
)
from apps.api.domain.layouts import (
    LayoutConfig as LayoutConfig,
)
from apps.api.domain.library import Storage
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Job, Transaction
from apps.api.domain.records import Receipt as Receipt
from apps.api.domain.verify_text import digest, valid
from apps.api.domain.workflow import Actor, Stage, States, advance
from apps.api.services import author_state, layout_files, sections
from apps.api.services.audit import change, scoped
from apps.api.services.uploads import PDF, WORD


@dataclass(frozen=True)
class Context:
    tx: Layouts
    title: str
    code: str
    book: Book
    states: States
    sources: tuple[layout_files.Source, ...]
    parts: tuple[Segment, ...]
    fonts: tuple[str, ...]
    basis: str
    old: Layout | None


def port(tx: Transaction) -> Layouts:
    """获取支持排版快照及租约的事务，缺端口抛 OFFLINE。"""
    if not isinstance(tx, Layouts):
        raise BusinessError(Code.OFFLINE)
    return tx


def load(tx: Transaction, project: int, revision: int | None, *, lock: bool = True) -> Context:
    """按五阶段权限读取有效成书来源。授权、上游确认或版本失效即拒绝。"""
    ctx = author_state.load(tx, project, revision, 5, lock=lock)
    book = sections.opened(ctx)
    sections.freeze(ctx, book)
    unit = port(tx)
    old = unit.layout(project, lock)
    if old and old.project != project:
        raise BusinessError(Code.DENIED)
    sources = layout_files.bindings(ctx, book, lock=lock)
    title = ctx.source.project.title
    tender = ctx.source.tender
    parts = segments(book)
    # 同文另存也必须重新复验。独立未采用草稿和仅推进项目版不计入正文。
    facts = [(s.id, s.version) for s in book.sections]
    basis = digest(
        [
            tx.actor.org,
            project,
            title,
            tender.package,
            tender.tender_code,
            ctx.basis,
            facts,
            [asdict(n) for n in book.nodes],
            [asdict(s) for s in parts],
            [asdict(s) for s in sources],
        ]
    )
    return Context(
        unit,
        title,
        tender.tender_code,
        book,
        ctx.states,
        sources,
        parts,
        required_fonts(tender),
        basis,
        old,
    )


def current(ctx: Context) -> Layout | None:
    """仅返回对应本项目现版的排版结果，不沿用旧版或已撤销的确认。"""
    state = ctx.old
    if (
        not state
        or state.revision != ctx.book.revision
        or state.package != ctx.book.package
        or state.basis != ctx.basis
    ):
        return None
    expected = Stage.CONFIRMED if state.status == "confirmed" else Stage.ACTIVE
    return state if ctx.states[4] is expected else None


def checked(ctx: Context) -> Layout:
    """返回同版且证明完整的排版，缺证或被阻断抛 LAYOUT。"""
    state = current(ctx)
    if not state or not valid(state, ctx.parts, ctx.fonts):
        raise BusinessError(Code.LAYOUT)
    return state


def require_layout(tx: Transaction, project: int, revision: int, stage: int) -> None:
    """阶段六三入口复用人工确认和证明校验。非终审无动作，未确认拒绝。"""
    if stage == 6 and checked(load(tx, project, revision, lock=False)).status != "confirmed":
        raise BusinessError(Code.STAGE)


def job_input(tx: Transaction, job: Job) -> tuple[Context, Layout]:
    """核实任务关联的上游与当前项目版。取消后重试也不能借用过时输入。"""
    if not job.project or job.kind != LAYOUT_JOB or not job.current:
        raise BusinessError(Code.JOB)
    ctx = load(tx, job.project, None)
    state = current(ctx)
    if not state or state.job != job.id or state.status not in ("processing", "rendering"):
        raise BusinessError(Code.STALE)
    if tx.job(job.id, True) != job:
        raise BusinessError(Code.STALE)
    return ctx, state


def save(ctx: Context, state: Layout, states: States, request: UUID | None = None) -> Layout:
    """同一事务保存并核对实际写入。仅入队时允许仓储分配任务号，其他偏差回滚。"""
    result = ctx.tx.save_layout(state, states, request)
    expected = replace(state, job=result.job) if request else state
    if result != expected or not result.job:
        raise BusinessError(Code.STALE)
    after = load(ctx.tx, state.project, state.revision, lock=False)
    if after.states != states or current(after) != expected:
        raise BusinessError(Code.STALE)
    return result


def _available(ctx: Context) -> LayoutConfig:

    state = current(ctx)
    if state and state.job and state.status in ("processing", "rendering"):
        if ctx.tx.job(state.job, True).status not in ("failed", "cancelled"):
            raise BusinessError(Code.JOB)
    return state.config if state else initial()


def enqueue(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    config: LayoutConfig,
    source: str,
) -> Receipt:
    """按人工提交的合法样式入队。建议过期、输入漂移或重复生成冲突拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        ctx = load(tx, project, revision)
        previous = _available(ctx)
        styles(config)
        if source not in ("manual", "suggestion") or (
            source == "suggestion" and adjustment(previous) != config
        ):
            raise BusinessError(Code.LAYOUT)
        stages = layout_states(ctx.states, previous != config)
        new = Layout(project, revision + 1, ctx.book.package, ctx.basis, config)
        saved = save(ctx, new, stages, request)
        if not saved.job or owner(tx, saved.job) != actor:
            raise BusinessError(Code.DENIED)
        job = tx.job(saved.job, True)
        if (
            job.project != project
            or job.id != saved.job
            or job.kind != LAYOUT_JOB
            or not job.current
            or job.status != "queued"
        ):
            raise BusinessError(Code.JOB)
        return {"id": project, "revision": saved.revision, "job": saved.job}

    action = "采纳版式建议" if source == "suggestion" else "排版复验"
    return change(
        db, actor, request, action, f"项目/{project}", [revision, source, asdict(config)], perform
    )


def ignore(db: Database, actor: Actor, project: int, request: UUID, revision: int) -> Receipt:
    """记录本次明确忽略，返回项目版，不重排或改变内容。无建议则拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        if adjustment(_available(load(tx, project, revision))) is None:
            raise BusinessError(Code.LAYOUT)
        return {"id": project, "revision": revision}

    return change(db, actor, request, "忽略版式建议", f"项目/{project}", revision, perform)


def _inspect(
    db: Database, actor: Actor, storage: Storage, project: int, revision: int, proof: str | None
) -> tuple[Layout, bytes]:
    with scoped(db, actor) as tx:
        ctx = load(tx, project, revision, lock=False)
        state = checked(ctx)
        if proof is not None and (not state.proof or state.proof.digest != proof):
            raise BusinessError(Code.LAYOUT)
    docx = layout_files.read(storage, actor, state.docx, WORD)
    layout_files.read(storage, actor, state.pdf, PDF)
    refs = tuple(item.ref for item in layout_files.originals(storage, actor, ctx.sources))
    if refs != tuple(page.attachment for page in state.pages if page.attachment):
        raise BusinessError(Code.LAYOUT)
    return state, docx


def finish(
    db: Database, actor: Actor, storage: Storage, project: int, request: UUID, revision: int
) -> Receipt:
    """核实私桶实物与逐段证明后人工确认阶段五，返回新项目版。旧证据或并发冲突拒绝。"""

    before: Layout | None = None

    def prepare() -> None:
        nonlocal before
        before, _ = _inspect(db, actor, storage, project, revision, None)

    def perform(tx: Transaction) -> Receipt:
        ctx = load(tx, project, revision)
        if before is None or checked(ctx) != before or before.status != "ready":
            raise BusinessError(Code.LAYOUT)
        states = advance(ctx.states, 5, human=True, ready=True)
        saved = save(ctx, replace(before, status="confirmed", revision=revision + 1), states)
        return {"id": project, "revision": saved.revision, "stage": 6}

    return change(
        db, actor, request, "确认排版", f"项目/{project}", revision, perform, prepare=prepare
    )


def draft(
    db: Database,
    actor: Actor,
    storage: Storage,
    project: int,
    request: UUID,
    revision: int,
    proof: str,
) -> bytes:
    """二次确认后交付核验过的逐页水印草稿，重放也要重查权限和内容。"""
    before: Layout | None = None
    docx: bytes | None = None

    def prepare() -> None:
        nonlocal before, docx
        before, docx = _inspect(db, actor, storage, project, revision, proof)

    def perform(tx: Transaction) -> Receipt:
        if checked(load(tx, project, revision)) != before:
            raise BusinessError(Code.STALE)
        return {"id": project, "revision": revision}

    change(
        db,
        actor,
        request,
        "导出水印草稿",
        f"项目/{project}",
        [revision, proof],
        perform,
        prepare=prepare,
    )
    if docx is None:
        before, docx = _inspect(db, actor, storage, project, revision, proof)
    with scoped(db, actor) as tx:
        if checked(load(tx, project, revision, lock=False)) != before:
            raise BusinessError(Code.STALE)
    return docx
