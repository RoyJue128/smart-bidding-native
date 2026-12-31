# 将人工选择绑定到本次规则、证据和锚点，真实补件重新核算。
# 历史和说明不会修改合规结论。终审保留原始风险与暂不响应记录。
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from uuid import UUID

from apps.api.domain.decisions import allowed, validate
from apps.api.domain.eligibility import cap
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Decision, Matching, Material
from apps.api.domain.pricing import omission, threshold, totals
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.workflow import Actor, advance
from apps.api.services.audit import change
from apps.api.services.match_state import Context, active, current, evidence, load, save
from apps.api.services.matching import calculate

_COLORS = ("green", "amber", "red")


@dataclass(frozen=True)
class Result:
    id: int
    revision: int
    risk: str
    reviewStage: int


def _attach(
    ctx: Context, state: Matching, material: Material, choice: Decision
) -> tuple[Matching, Decision]:
    if choice.action != "added_asset" or choice.source:
        raise BusinessError(Code.BAD)
    retained = tuple(
        item
        for item in state.materials
        if item.id != material.id
        and (item.purpose != material.purpose or material.purpose == "contract")
    )
    updated = calculate(ctx, state.offer, (*retained, material))
    finding = next((f for f in updated.findings if f.id == choice.finding), None)
    if not finding:
        raise BusinessError(Code.MATCH)
    source = next((ref for ref in finding.evidence if ref.id == material.id), None)
    if not source:
        raise BusinessError(Code.BAD)
    return updated, replace(choice, source=source)


def _decide(ctx: Context, choice: Decision, material: Material | None) -> Receipt:
    state = current(ctx, lock=True)
    old = next((f for f in state.findings if f.id == choice.finding), None)
    if not old or state.status != "ready":
        raise BusinessError(Code.MATCH)
    updated = replace(state, revision=state.revision + 1, job=None)
    if material:
        updated, choice = _attach(ctx, state, material, choice)
    elif choice.action == "added_asset":
        raise BusinessError(Code.BAD)
    validate(old, choice)
    if choice.source:
        evidence(ctx, choice.source, lock=True)
    prior = tuple(
        d
        for d in state.decisions
        if d.finding != choice.finding and _unchanged(state, updated, d.finding)
    )
    result = replace(updated, decisions=(*prior, choice))
    save(ctx, result, active(ctx))
    item = next(f for f in result.findings if f.id == old.id)
    return {
        "id": state.project,
        "revision": result.revision,
        "color": _COLORS.index(item.risk),
        "reviewStage": 6 if choice.action == "deferred" else 0,
    }


def _unchanged(old: Matching, new: Matching, identifier: str) -> bool:
    before = next((i for i in old.findings if i.id == identifier), None)
    after = next((i for i in new.findings if i.id == identifier), None)
    return bool(
        before
        and after
        and before.reason == after.reason
        and before.risk == after.risk
        and before.evidence == after.evidence
        and before.missing == after.missing
    )


def decide(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    rule_version: int,
    choice: Decision,
    material: Material | None,
) -> Result:
    """绑定四选一动作并返回本期风险及终审阶段。无权、输入过期或无明确理由拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        ctx = load(tx, project, revision, rule_version)
        return _decide(ctx, choice, material)

    payload = [revision, rule_version, asdict(choice), material and asdict(material)]
    receipt = change(db, actor, request, "核对匹配缺口", f"项目/{project}", payload, perform)
    return Result(project, receipt["revision"], _COLORS[receipt["color"]], receipt["reviewStage"])


def finish(db: Database, actor: Actor, project: int, request: UUID, revision: int) -> Receipt:
    """明确人工确认本版并开放第三阶段。硬性报价错误、未处理缺口或任何失效证据拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        ctx = load(unit, project, revision, None)
        state = current(ctx, lock=True)
        if state.status != "ready" or not allowed(state.findings, state.decisions):
            raise BusinessError(Code.MATCH)
        view = totals(state.offer, cap(ctx.tender))
        if (
            not view.limitWan
            or not Decimal(view.totalWan)
            or threshold(view, ctx.rules.limit_warn_pct) == "red"
        ):
            raise BusinessError(Code.MATCH)
        if omission(view.totalWan, state.offer.omitted_wan) == "red":
            raise BusinessError(Code.MATCH)
        states = advance(active(ctx, False), 2, human=True, ready=True)
        save(ctx, replace(state, revision=revision + 1, status="confirmed", job=None), states)
        return {"id": project, "revision": revision + 1, "stage": 3}

    return change(db, actor, request, "确认材料与报价", f"项目/{project}", revision, perform)
