# 人工启动扫描、逐项豁免、明确选择格式后申请正式导出。每次写入均绑定项目版本与请求号。
# 不在接入层或技能中修改裁决，撤销、超时和失败只能显式恢复。
from dataclasses import replace
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Transaction
from apps.api.domain.records import Receipt as Receipt
from apps.api.domain.review import EXPORT, SCAN, Report
from apps.api.domain.waivers import check, notices, order
from apps.api.domain.workflow import Actor, Stage, start
from apps.api.services import review_state as state
from apps.api.services.audit import change


def _queue(ctx: state.Context, report: Report, request: UUID, kind: str) -> Receipt:
    stages = ctx.frozen.states
    if stages[-1] != Stage.ACTIVE:
        stages = start(stages, 6, human=True)
    saved = state.save(ctx, report, stages, request)
    if not saved.job or owner(ctx.unit, saved.job) != ctx.unit.actor:
        raise BusinessError(Code.DENIED)
    job = ctx.unit.job(saved.job, True)
    if (job.id, job.project, job.kind, job.status, job.current) != (
        saved.job,
        report.project,
        kind,
        "queued",
        True,
    ):
        raise BusinessError(Code.JOB)
    return {"id": report.project, "revision": report.revision, "job": saved.job}


def enqueue(
    db: Database, actor: Actor, project: int, request: UUID, revision: int, proof: str
) -> Receipt:
    """按当前证明新建一次扫描，返回任务号。重扫不复用旧决定，并发任务拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        ctx = state.load(tx, project, revision)
        if ctx.initial.proof != proof:
            raise BusinessError(Code.LAYOUT)
        old = state.current(ctx)
        if old and old.job and old.status in ("processing", "exporting"):
            if tx.job(old.job, True).status not in ("failed", "cancelled"):
                raise BusinessError(Code.JOB)
        return _queue(ctx, ctx.initial, request, SCAN)

    return change(db, actor, request, "终审扫描", f"项目/{project}", [revision, proof], perform)


def waive(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    review: int,
    issue: str,
    reason: str,
    confirmed: bool,
) -> Receipt:
    """校验不可豁免项与明确确认，追加决定并返回代号。过期或不一致回滚。"""

    def perform(tx: Transaction) -> Receipt:
        ctx = state.load(tx, project, revision)
        current = state.validated(ctx)
        check(current, review, issue, reason, confirmed)
        decision = ctx.unit.waive(project, revision, review, issue, reason, request)
        if (decision.issue, decision.reason, decision.alias) != (issue, reason, actor.alias):
            raise BusinessError(Code.REVIEW)
        expected = replace(current, waivers=(*current.waivers, decision))
        notices(expected)
        if ctx.unit.review(project) != expected:
            raise BusinessError(Code.REVIEW)
        return {"id": project, "revision": revision, "review": review, "decision": decision.id}

    return change(
        db,
        actor,
        request,
        "终审逐项豁免",
        f"项目/{project}",
        [revision, review, issue, reason, confirmed],
        perform,
    )


def export(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    review: int,
    formats: tuple[str, ...],
    confirmed: bool,
) -> Receipt:
    """核对人工导出意图及最新扫描，返回排队号。未放行、旧版或重复定稿拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        if confirmed is not True:
            raise BusinessError(Code.BAD)
        ctx = state.load(tx, project, revision)
        result = order(state.validated(ctx), review, formats)
        return _queue(ctx, result, request, EXPORT)

    return change(
        db,
        actor,
        request,
        "确认并申请定稿",
        f"项目/{project}",
        [revision, review, formats, confirmed],
        perform,
    )
