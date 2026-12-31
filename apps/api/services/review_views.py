# 返回当前终审授权视图，不公开原文、私桶地址、跨项目名称或上次失效的决定。
# 简报留在扫描时点，五检及四项计数根据本轮处置实时计算。
from dataclasses import dataclass

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Project
from apps.api.domain.review import CheckSummary, Report, Waiver
from apps.api.domain.waivers import allowed, counts
from apps.api.domain.workflow import Actor, Stage, States
from apps.api.services import review_state as state
from apps.api.services.audit import scoped


@dataclass(frozen=True)
class ReviewCounts:
    open: int = 0
    red: int = 0
    closed: int = 0
    legacy: int = 0


@dataclass(frozen=True)
class IssueView:
    id: str
    kind: str
    rule: str
    title: str
    risk: str
    state: str
    stage: int
    section: str
    row: int
    column: int
    anchorId: str
    finding: str
    hint: str
    waiver: Waiver | None


@dataclass(frozen=True)
class FinalFile:
    format: str
    size: int
    digest: str


@dataclass(frozen=True)
class ReviewView:
    id: int
    revision: int
    inputRevision: int
    package: str
    states: States
    status: str
    proofId: str
    review: int | None
    job: int | None
    summary: ReviewCounts
    checks: tuple[CheckSummary, ...]
    issues: tuple[IssueView, ...]
    brief: str
    canExport: bool
    snapshot: int | None
    formats: tuple[str, ...]
    files: tuple[FinalFile, ...]
    fallback: bool = False


def _issues(report: Report) -> tuple[IssueView, ...]:
    waived = {w.issue: w for w in report.waivers}
    result = []
    for i in report.issues:
        decision = waived.get(i.id)
        flag = "closed" if i.risk == "green" else "open"
        result.append(
            IssueView(
                i.id,
                i.kind,
                i.rule,
                i.title,
                i.risk,
                "waived" if decision else flag,
                i.stage,
                i.section,
                i.row,
                i.column,
                i.anchor_id,
                i.finding,
                i.hint,
                decision,
            )
        )
    return tuple(result)


def view(project: Project, state: Report, status: str) -> ReviewView:
    """投影当前报告及定位，只有排队或执行中的快照返回对应任务号。无效决定抛 REVIEW。"""
    checks = counts(state) if state.issues else ()
    summary = ReviewCounts(
        sum(c.open for c in checks),
        sum(c.red for c in checks),
        sum(c.closed for c in checks),
        sum(i.kind in ("deferred", "placeholders") and i.risk != "green" for i in state.issues),
    )
    files = tuple(FinalFile(f.format, f.artifact.size, f.artifact.digest) for f in state.files)
    job = state.job if status in ("processing", "exporting") else None
    return ReviewView(
        state.project,
        project.revision,
        state.revision,
        state.package,
        project.states,
        status,
        state.proof,
        state.review,
        job,
        summary,
        checks,
        _issues(state),
        state.brief,
        status == "ready" and allowed(state),
        state.snapshot,
        state.formats,
        files,
        state.fallback,
    )


def overview(db: Database, actor: Actor, project: int, revision: int) -> ReviewView:
    """按项目版本查询，已过期输入只展示重扫入口。越权、缺证明或旧版本拒绝。"""
    with scoped(db, actor) as tx:
        item = tx.project(project)
        if item.revision != revision:
            raise BusinessError(Code.STALE)
        if item.states[-1] == Stage.CONFIRMED:
            return view(item, state.published(tx, item), "published")
        ctx = state.load(tx, project, revision, lock=False)
        current = state.current(ctx)
        if not current:
            return view(item, ctx.initial, "stale" if ctx.old else "empty")
        if current.status in ("ready", "exporting"):
            state.validated(ctx)
        elif current.status != "processing":
            raise BusinessError(Code.REVIEW)
        return view(item, current, current.status)
