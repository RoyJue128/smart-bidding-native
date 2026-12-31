# 后台任务先按授权版本算风险，再用组织内混合检索找候选，最后只向建议适配器传枚举。
# 长步骤无事务，按原发起人独立续租。失租、归档和输入过期一律不得发布。
import logging
from dataclasses import dataclass, replace
from uuid import uuid4

from apps.api.domain import skill_points
from apps.api.domain.certificates import warnings
from apps.api.domain.clean_blocks import eligible
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Embedder
from apps.api.domain.matches import Advisor, Evidence, Finding, Matching, Sheets
from apps.api.domain.online import Online
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Project, Transaction
from apps.api.domain.tenders import Tender
from apps.api.domain.workflow import Actor
from apps.api.services.audit import scoped
from apps.api.services.catalog import library, version
from apps.api.services.jobs import publishable
from apps.api.services.library_lease import LeaseLost, LeaseWatch
from apps.api.services.match_state import MATCH_JOB, Context, port, save
from apps.api.services.matching import calculate, task_input
from apps.api.services.outbound import Run, Scope, completed, failure_message
from apps.api.services.retrieval import embed
from apps.api.services.screening import Screening, bind
from apps.api.services.skill_calls import Advice

_LOG = logging.getLogger(__name__)
_TERMS = {
    "STAR_1": "信创数据库公告目录截图",
    "STAR_3": "监控兼容证明",
    "CERTIFICATE": "电磁兼容型式试验",
    "PERFORMANCE": "输电线路无人机巡检系统销售合同",
    "POWER": "输入功率",
    "WIND": "抗风",
    "SHELL": "外壳材质",
    "LIMIT": "报价",
    "OMISSION": "分项清单",
    "PARTS": "零整比",
    "MANUAL": "资格证明",
}
_DEVIATIONS = ("POWER", "WIND", "SHELL")
TOP = 3


@dataclass(frozen=True)
class Tools:
    embedder: Embedder | None
    advisor: Advisor | None
    sheets: Sheets | None
    online: Online | None = None
    screening: Screening | None = None


@dataclass(frozen=True)
class Claim:
    job: int
    lease: int
    state: Matching


def _claim(db: Database, actor: Actor, identifier: int) -> Claim | None:
    with scoped(db, actor) as tx:
        job = tx.job(identifier, True)
        if job.status != "queued" or job.kind != MATCH_JOB or not job.current:
            return None
        _, state = task_input(tx, job)
        if owner(tx, job.id) != actor:
            raise BusinessError(Code.DENIED)
        tx.transition(job, "running", "核算规则与候选材料", max(10, job.progress))
        tx.log(uuid4(), "领取匹配任务", f"任务/{job.id}", "成功")
        return Claim(identifier, job.revision + 1, state)


def _monitor(db: Database, actor: Actor, claim: Claim) -> LeaseWatch:
    def renew() -> None:
        with scoped(db, actor) as tx:
            port(tx).renew_match_job(claim.job, claim.lease)

    return LeaseWatch(renew)


def _context(db: Database, actor: Actor, claim: Claim) -> tuple[Matching, Tender, Project]:
    with scoped(db, actor) as tx:
        job = tx.job(claim.job, True)
        if not publishable(job, claim.lease) or owner(tx, job.id) != actor:
            raise LeaseLost()
        ctx, state = task_input(tx, job)
        if state != claim.state:
            raise LeaseLost()
        result = calculate(ctx, state.offer, state.materials)
        return replace(result, revision=state.revision, job=state.job), ctx.tender, ctx.project


def valid_candidate(ctx: Context, ref: Evidence) -> bool:
    """按截止日和当前组织复查候选页。版本冲突抛 STALE，失效时返回假。"""
    item = version(library(ctx.tx), ref.kind, ref.id, ref.revision)
    if (
        not 1 <= ref.page <= item.pages
        or not eligible(item)
        or not any(block.page == ref.page for block in item.blocks)
    ):
        return False
    if item.category in ("company", "qualification") and ctx.end is None:
        return False
    if ref.kind == "history":
        return True
    if item.category == "contract" and not {"stamp", "date", "scope"} <= {
        f.name for f in item.fields if f.value
    }:
        return False
    return ctx.end is None or warnings(item, ctx.rules, ctx.end)[0] not in (
        "expired",
        "missing",
        "review",
    )


def _search(
    db: Database, actor: Actor, tools: Tools, claim: Claim, rule: str
) -> tuple[Evidence, ...]:
    term = _TERMS[rule]
    vector = embed(tools.embedder, term)
    with scoped(db, actor) as tx:
        job = tx.job(claim.job, True)
        if not publishable(job, claim.lease) or owner(tx, job.id) != actor:
            raise LeaseLost()
        ctx, state = task_input(tx, job)
        results = []
        hits = ctx.tx.match_search(state.project, state.revision, "all", term, vector, TOP)
        for hit in hits:
            if hit.kind not in ("history", "asset"):
                raise BusinessError(Code.DENIED)
            entry = version(library(tx), hit.kind, hit.id, hit.revision)
            if not 0 <= hit.index < len(entry.blocks):
                raise BusinessError(Code.STALE)
            ref = Evidence(hit.kind, hit.id, hit.revision, entry.blocks[hit.index].page)
            if ref not in results and valid_candidate(ctx, ref):
                results.append(ref)
        return tuple(results[:TOP])


def _advise(item: Finding, advisor: Advisor | None) -> str:
    if item.risk == "green" or not advisor:
        return ""
    skill = "deviation-table-draft" if item.rule in _DEVIATIONS else "gap-remediation-advisor"
    text = advisor.advise(skill, item.rule, item.risk, item.missing)
    if type(text) is not str or not text.strip() or len(text) > 1000 or "\x00" in text:
        raise BusinessError(Code.BAD)
    return text


def _route(db: Database, actor: Actor, claim: Claim, tools: Tools) -> Run:
    def verify(tx: Transaction) -> None:
        if task_input(tx, tx.job(claim.job, True))[1] != claim.state:
            raise BusinessError(Code.STALE)

    state = claim.state
    scope = Scope(db, actor, state.project, state.revision, 2, verify, claim.job, claim.lease)
    run = Run.start(scope, tools.online)
    if run.online is not None and tools.screening is None:
        raise BusinessError(Code.OFFLINE)
    return run


def _enrich(
    db: Database, actor: Actor, tools: Tools, claim: Claim, watch: LeaseWatch, run: Run
) -> Matching:
    state, tender, project = _context(db, actor, claim)
    run, tender = bind(run, tools.screening, project, tender)
    choices = {}
    for rule in dict.fromkeys(item.rule for item in state.findings):
        watch.check()
        choices[rule] = _search(db, actor, tools, claim, rule)
    result = []
    blocked = {row.id for row in tender.clauses if row.isolated}
    for part, item in enumerate(state.findings, 1):
        watch.check()
        points = skill_points.gap(tender, state, item) if run.online else ()
        advisor: Advisor | None = tools.advisor
        if tools.advisor and item.anchor_id not in blocked:
            advisor = Advice(run, tools.advisor, part, points)
        advice = _advise(item, advisor)
        fallback = run.recovery.used(part)
        result.append(
            replace(item, candidates=choices[item.rule], advice=advice, fallback=fallback)
        )
    return replace(state, findings=tuple(result))


def _publish(
    db: Database,
    actor: Actor,
    claim: Claim,
    result: Matching | None,
    run: Run | None = None,
    failure: str = "",
) -> None:
    with scoped(db, actor) as tx:
        if run:
            run.check_mode(tx)
        job = tx.job(claim.job, True)
        if not publishable(job, claim.lease) or owner(tx, job.id) != actor:
            return
        ctx, state = task_input(tx, job)
        if state != claim.state:
            return
        if result is None:
            tx.transition(
                job, "failed", failure or "请核对材料和本机检索环境后重试。", job.progress
            )
            tx.log(uuid4(), "材料匹配", f"任务/{job.id}", "失败")
            return
        if any(not valid_candidate(ctx, ref) for f in result.findings for ref in f.candidates):
            raise BusinessError(Code.STALE)
        save(ctx, result, ctx.project.states)
        tx.transition(job, "succeeded", completed("材料匹配已完成，请复核。", run), 100)
        tx.log(uuid4(), "材料匹配", f"任务/{job.id}", "成功")


def dispatch(db: Database, viewer: Actor, tools: Tools, identifier: int) -> None:
    """通知已有的组织内任务，以发起人领取执行。错误脱敏并留待手动重试，无返回。"""
    try:
        with scoped(db, viewer) as tx:
            job = tx.job(identifier)
            if job.kind != MATCH_JOB or job.status != "queued" or not job.current:
                return
            actor = owner(tx, identifier)
        claim = _claim(db, actor, identifier)
        if not claim:
            return
        try:
            with _monitor(db, actor, claim) as watch:
                run = _route(db, actor, claim, tools)
                result = _enrich(db, actor, tools, claim, watch, run)
            _publish(db, actor, claim, result, run)
        except LeaseLost:
            raise
        except Exception as error:
            _publish(db, actor, claim, None, failure=failure_message(error))
            raise
    except Exception:
        _LOG.warning('{"event":"match_not_published"}')
