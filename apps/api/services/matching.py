# 组织内按明确版本执行规则和重算。后台候选另由任务在事务外处理。
# 规则变化不能被旧处理覆盖，任何失效材料都须从有效结果撤下。
from dataclasses import asdict, replace
from uuid import UUID

from apps.api.domain.eligibility import evaluate
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Matching, Material, Offer
from apps.api.domain.operations import owner
from apps.api.domain.pricing import same_offer
from apps.api.domain.records import Database, Job, Receipt, Transaction
from apps.api.domain.workflow import Actor, Stage, States, after_change, reopen
from apps.api.services.audit import change
from apps.api.services.match_state import (
    MATCH_JOB,
    Context,
    active,
    basis,
    bindings,
    current,
    evidence,
    load,
    port,
    remaining,
    save,
)


def calculate(ctx: Context, offer: Offer, materials: tuple[Material, ...]) -> Matching:
    """按已锁当前版本核算下一版，同步校验所有输入材料，缺证或失效拒绝。"""
    entries = bindings(ctx, materials)
    findings = evaluate(ctx.tender, ctx.end, ctx.rules, offer, materials, entries)
    return Matching(
        ctx.project.id,
        ctx.project.revision + 1,
        ctx.rules.revision,
        ctx.tender.package,
        "ready",
        basis(ctx, offer, materials),
        offer,
        materials,
        findings,
    )


def input_states(ctx: Context, offer: Offer, materials: tuple[Material, ...]) -> States:
    """在项目锁内按授权报价、选材版本及引用比较实质变更，返回写入状态。缺确认快照拒绝。"""
    states = active(ctx)
    if ctx.project.states[1] != Stage.CONFIRMED:
        return states
    old = ctx.old
    if not old or old.status != "confirmed":
        raise BusinessError(Code.STALE)
    changed = (
        not same_offer(old.offer, offer)
        or set(old.materials) != set(materials)
        or not _valid_sources(ctx, old)
    )
    return after_change(ctx.project.states, 2, states, changed=changed)


def enqueue(
    db: Database,
    actor: Actor,
    identifier: int,
    request: UUID,
    revision: int,
    rule_version: int,
    materials: tuple[Material, ...] | None,
) -> Receipt:
    """按当前版本和选材提交匹配任务，返回原子排队回执。旧版、失效材料拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        ctx = load(unit, identifier, revision, rule_version)
        chosen = remaining(ctx) if materials is None else materials
        bindings(ctx, chosen)
        offer = ctx.old.offer if ctx.old else Offer()
        state = Matching(
            identifier,
            revision + 1,
            rule_version,
            ctx.tender.package,
            "processing",
            basis(ctx, offer, chosen),
            offer,
            chosen,
        )
        saved = ctx.tx.save_matching(state, input_states(ctx, offer, chosen), request)
        if not saved.job or replace(saved, job=None) != state:
            raise BusinessError(Code.STALE)
        job = ctx.tx.job(saved.job, True)
        if (
            job.status != "queued"
            or job.kind != MATCH_JOB
            or not job.current
            or job.project != identifier
        ):
            raise BusinessError(Code.JOB)
        if owner(ctx.tx, job.id) != actor:
            raise BusinessError(Code.DENIED)
        return {"id": identifier, "revision": saved.revision, "job": job.id}

    payload = [
        revision,
        rule_version,
        None if materials is None else [asdict(m) for m in materials],
    ]
    return change(db, actor, request, "重新匹配", f"项目/{identifier}", payload, perform)


def task_input(unit: Transaction, job: Job) -> tuple[Context, Matching]:
    """按锁定任务复核项目、原输入和领取状态，旧任务或错误类型拒绝。"""
    if not job.project or job.kind != MATCH_JOB or not job.current:
        raise BusinessError(Code.JOB)
    ctx = load(unit, job.project, None, None)
    item = current(ctx, lock=True)
    if item.job != job.id or item.status != "processing" or unit.job(job.id, True) != job:
        raise BusinessError(Code.STALE)
    return ctx, item


def _review(states: States) -> States:
    if states[1] in {Stage.OPEN, Stage.REVIEW}:
        return states
    tail = reopen(states, 2)
    return (tail[0], Stage.REVIEW, *tail[2:])


def _valid_sources(ctx: Context, old: Matching) -> bool:
    try:
        for choice in old.decisions:
            if choice.source:
                evidence(ctx, choice.source, lock=True)
    except BusinessError as error:
        if error.code in (Code.DENIED, Code.STALE):
            return False
        raise
    return True


def _recompute(ctx: Context) -> tuple[Matching, States]:
    old = ctx.old
    offer = old.offer if old else Offer()
    updated = calculate(ctx, offer, remaining(ctx))
    changed = False
    if old and old.status in {"ready", "confirmed"}:
        prior = tuple(replace(f, candidates=(), advice="", fallback=False) for f in old.findings)
        changed = (
            prior != updated.findings
            or updated.materials != old.materials
            or not _valid_sources(ctx, old)
        )
        if not changed and old.revision == ctx.project.revision:
            return replace(updated, status=old.status, decisions=old.decisions), ctx.project.states
    states = ctx.project.states
    return updated, after_change(states, 2, _review(states), changed=changed)


def refresh(unit: Transaction, request: UUID, rule_version: int) -> None:
    """在保存规则的同一事务内按项目号重算适用项目。任何版本冲突回滚，不覆写定稿。"""
    tx = port(unit)
    for identifier in sorted(set(tx.matchable_projects())):
        ctx = load(unit, identifier, None, rule_version)
        state, states = _recompute(ctx)
        save(ctx, state, states)
        tx.log(request, "校验规则重算", f"项目/{identifier}", "成功")
