# 仅投影当前有权访问的匹配、报价和决策。失效时撤掉旧判断和过期候选。
# 不返回内部输入摘要、对象键、检索向量或文件路径。
from dataclasses import dataclass

from apps.api.domain.eligibility import cap, shell_deduction
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Evidence, Finding, Matching, Offer
from apps.api.domain.pricing import Totals, totals
from apps.api.domain.records import Database
from apps.api.domain.scoring import performance
from apps.api.domain.workflow import Actor, States
from apps.api.services.audit import scoped
from apps.api.services.match_state import Context, bindings, current, load, remaining
from apps.api.services.match_tasks import valid_candidate


@dataclass(frozen=True)
class PriceView:
    itemName: str
    qty: str
    unitPriceWan: str
    role: str


@dataclass(frozen=True)
class ParameterView:
    key: str
    value: str


@dataclass(frozen=True)
class OfferView:
    rows: tuple[PriceView, ...]
    parameters: tuple[ParameterView, ...]
    omittedWan: str
    roundingAccepted: bool


@dataclass(frozen=True)
class MaterialView:
    id: int
    revision: int
    purpose: str
    signedDate: str
    voltageKv: str
    scope: str


@dataclass(frozen=True)
class FindingView:
    id: str
    anchorId: str
    group: str
    rule: str
    risk: str
    reason: str
    missing: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    candidates: tuple[Evidence, ...]
    advice: str
    fallback: bool = False


@dataclass(frozen=True)
class DecisionView:
    finding: str
    action: str
    reason: str
    source: Evidence | None
    reviewStage: int


@dataclass(frozen=True)
class MatchOverview:
    id: int
    revision: int
    ruleVersion: int
    package: str
    status: str
    job: int | None
    states: States
    offer: OfferView
    totals: Totals
    materials: tuple[MaterialView, ...]
    findings: tuple[FindingView, ...]
    decisions: tuple[DecisionView, ...]
    performanceScore: str
    deduction: str


def offer_view(offer: Offer) -> OfferView:
    """把已验证报价映射成网页和导入共享的公开形状，无外部访问。"""
    return OfferView(
        tuple(PriceView(r.item_name, r.qty, r.unit_price_wan, r.role) for r in offer.rows),
        tuple(ParameterView(p.key, p.value) for p in offer.parameters),
        offer.omitted_wan,
        offer.rounding_accepted,
    )


def _show(ctx: Context, ref: Evidence) -> bool:
    try:
        return valid_candidate(ctx, ref)
    except BusinessError as error:
        if error.code in (Code.STALE, Code.DENIED):
            return False
        raise


def _finding(ctx: Context, item: Finding) -> FindingView:
    candidates = tuple(c for c in item.candidates if _show(ctx, c))
    return FindingView(
        item.id,
        item.anchor_id,
        item.group,
        item.rule,
        item.risk,
        item.reason,
        item.missing,
        item.evidence,
        candidates,
        item.advice,
        item.fallback,
    )


def _state(ctx: Context) -> tuple[str, Matching | None]:
    if not ctx.old:
        return "empty", None
    try:
        state = current(ctx)
    except BusinessError as error:
        if error.code not in {Code.MATCH, Code.STALE, Code.DENIED}:
            raise
        return "stale", None
    return state.status, state


def overview(db: Database, actor: Actor, project: int, revision: int) -> MatchOverview:
    """输入成员、项目和版号，返回可追溯五组判断。越级、跨组织及过期请求拒绝。"""
    with scoped(db, actor) as unit:
        ctx = load(unit, project, revision, None, lock=False)
        status, state = _state(ctx)
        offer = ctx.old.offer if ctx.old else Offer()
        materials = state.materials if state else remaining(ctx)
        selected = tuple(
            MaterialView(m.id, m.revision, m.purpose, m.signed_date, m.voltage_kv, m.scope)
            for m in materials
        )
        rows = tuple(_finding(ctx, f) for f in state.findings) if state else ()
        actions = (
            tuple(
                DecisionView(
                    d.finding, d.action, d.reason, d.source, 6 if d.action == "deferred" else 0
                )
                for d in state.decisions
            )
            if state
            else ()
        )
        score = "0.00"
        if any(r.rule == "PERFORMANCE" for r in rows):
            score = performance(
                materials, bindings(ctx, materials, lock=False), ctx.end, ctx.rules
            ).score
        deduction = shell_deduction(ctx.tender, offer) if rows else "0.00"
        return MatchOverview(
            project,
            revision,
            ctx.rules.revision,
            ctx.tender.package,
            status,
            state.job if state else None,
            ctx.project.states,
            offer_view(offer),
            totals(offer, cap(ctx.tender)),
            selected,
            rows,
            actions,
            score,
            deduction,
        )
