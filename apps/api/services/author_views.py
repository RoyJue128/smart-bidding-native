# 只向有效成员返回当前包的大纲、章节和可点击证据，区分持久任务与页面空态。
# 草稿不作为已确认正文，撤下的历史材料不得继续在建议区显示。
from dataclasses import dataclass

from apps.api.domain.authoring import Node as Node
from apps.api.domain.authoring import Section
from apps.api.domain.coverage import Coverage
from apps.api.domain.eligibility import cap
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Evidence as Evidence
from apps.api.domain.pricing import totals
from apps.api.domain.records import Database
from apps.api.domain.tables import slots
from apps.api.domain.versions import placeholders
from apps.api.domain.workflow import Actor, Stage, States
from apps.api.services.audit import scoped
from apps.api.services.author_state import DRAFT, PLAN, Context, fresh, load, report
from apps.api.services.match_state import evidence
from apps.api.services.sections import opened


@dataclass(frozen=True)
class ScoreView:
    anchorId: str
    title: str


@dataclass(frozen=True)
class OutlineView:
    id: int
    revision: int
    package: str
    status: str
    job: int | None
    states: States
    nodes: tuple[Node, ...]
    scores: tuple[ScoreView, ...]
    assets: tuple[Evidence, ...]
    coverage: Coverage
    fallback: bool = False


@dataclass(frozen=True)
class SectionView(Node):
    version: int = 0
    human: str = ""
    draft: str = ""
    confirmed: bool = False
    history: tuple[Evidence, ...] = ()
    hints: tuple[str, ...] = ()
    placeholders: tuple[str, ...] = ()
    fields: tuple[str, ...] = ()
    fallback: bool = False


@dataclass(frozen=True)
class Contents:
    id: int
    revision: int
    package: str
    status: str
    job: int | None
    states: States
    sections: tuple[SectionView, ...]
    totalWan: str
    rmbUpper: str


def _status(ctx: Context) -> str:
    if not ctx.book:
        return "empty"
    if not fresh(ctx, ctx.book):
        return "stale"
    if ctx.book.task == PLAN:
        return "processing"
    return "confirmed" if ctx.states[2] == Stage.CONFIRMED else "ready"


def outline(db: Database, actor: Actor, project: int, revision: int) -> OutlineView:
    """按项目和版本读大纲。规划中不展示半成品，阶段未通过或越权拒绝。"""
    with scoped(db, actor) as tx:
        ctx = load(tx, project, revision, 3, lock=False)
        state = _status(ctx)
        book = ctx.book
        nodes = book.nodes if book and state in {"ready", "confirmed"} else ()
        job = book.job if book and state == "processing" else None
        scores = tuple(
            ScoreView(c.id, c.text) for c in ctx.source.tender.clauses if c.table == "scoring"
        )
        return OutlineView(
            project,
            revision,
            ctx.matched.package,
            state,
            job,
            ctx.states,
            nodes,
            scores,
            ctx.assets,
            report(ctx, nodes),
            bool(book and state in {"ready", "confirmed"} and book.fallback),
        )


def _visible(ctx: Context, item: Section) -> bool:
    try:
        for ref in item.history:
            evidence(ctx.source, ref)
    except BusinessError as error:
        if error.code in (Code.DENIED, Code.STALE):
            return False
        raise
    return True


def _chapter(ctx: Context, node: Node, item: Section) -> SectionView:
    if node.id != item.id:
        raise BusinessError(Code.STALE)
    show = _visible(ctx, item)
    return SectionView(
        node.id,
        node.parent,
        node.title,
        node.scores,
        node.assets,
        node.anchor,
        node.mode,
        node.mandatory,
        item.version,
        item.human,
        item.draft if show else "",
        item.confirmed,
        item.history if show else (),
        item.hints if show else (),
        placeholders(item.human),
        slots(node, ctx.source.tender),
        show and item.fallback,
    )


def contents(db: Database, actor: Actor, project: int, revision: int) -> Contents:
    """按本版大纲返回有序人工正文、独立建议、待补清单和核算金额。失效或未确认拒绝。"""
    with scoped(db, actor) as tx:
        ctx = load(tx, project, revision, 4, lock=False)
        book = opened(ctx)
        rows = tuple(_chapter(ctx, n, s) for n, s in zip(book.nodes, book.sections, strict=True))
        amount = totals(ctx.matched.offer, cap(ctx.source.tender))
        status = "confirmed" if ctx.states[3] == Stage.CONFIRMED else "ready"
        pending = book.task == DRAFT
        return Contents(
            project,
            revision,
            book.package,
            "processing" if pending else status,
            book.job if pending else None,
            ctx.states,
            rows,
            amount.totalWan,
            amount.rmb_upper,
        )
