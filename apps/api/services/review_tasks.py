# 终审与双格式发布任务共用短事务领取、续租、落库及失败回收。处理文档时不持有行锁。
# 先保存快照，再以相同领取版完成任务，同事务提交。只清理明确未发布的新对象。
import logging
from dataclasses import dataclass, replace
from uuid import uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Storage
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Job, Transaction
from apps.api.domain.review import SCAN, Report
from apps.api.domain.review import TASKS as TASKS
from apps.api.domain.waivers import release
from apps.api.domain.workflow import Actor, advance
from apps.api.services import review_files, review_state
from apps.api.services.audit import scoped
from apps.api.services.jobs import publishable
from apps.api.services.library_lease import LeaseLost, LeaseWatch
from apps.api.services.outbound import Run, Scope, completed, failure_message
from apps.api.services.review_files import Tools as Tools
from apps.api.services.screening import bind
from apps.api.services.skill_calls import Summary, Writing

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claim:
    identifier: int
    lease: int
    actor: Actor
    report: Report


def _claim(db: Database, viewer: Actor, identifier: int) -> Claim | None:
    with scoped(db, viewer) as tx:
        job = tx.job(identifier)
        if job.kind not in TASKS or job.status != "queued" or not job.current:
            return None
        actor = owner(tx, identifier)
    with scoped(db, actor) as tx:
        if tx.job(identifier, True) != job or owner(tx, identifier) != actor:
            return None
        _, state = review_state.job_input(tx, job)
        tx.transition(job, "running", "正在核对排版证明和原件", max(10, job.progress))
        tx.log(uuid4(), "领取终审任务", f"任务/{identifier}", "成功")
        return Claim(identifier, job.revision + 1, actor, state)


def _locked(tx: Transaction, claim: Claim) -> Job:
    job = tx.job(claim.identifier, True)
    if (
        job.id != claim.identifier
        or not publishable(job, claim.lease)
        or owner(tx, job.id) != claim.actor
    ):
        raise LeaseLost()
    return job


def _check(tx: Transaction, claim: Claim) -> review_state.Context:
    ctx, old = review_state.job_input(tx, _locked(tx, claim))
    if old != claim.report:
        raise LeaseLost()
    return ctx


def _load(db: Database, claim: Claim) -> review_state.Context:
    with scoped(db, claim.actor) as tx:
        return _check(tx, claim)


def _monitor(db: Database, claim: Claim) -> LeaseWatch:
    def renew() -> None:
        with scoped(db, claim.actor) as tx:
            review_state.port(tx).renew_review_job(claim.identifier, claim.lease)

    return LeaseWatch(renew)


def _route(db: Database, claim: Claim, tools: Tools) -> tuple[Tools, Run | None]:
    report = claim.report
    if tools.online is None or report.status != "processing":
        return tools, None
    scope = Scope(
        db,
        claim.actor,
        report.project,
        report.revision,
        6,
        lambda tx: _check(tx, claim),
        claim.identifier,
        claim.lease,
    )
    run = Run.start(scope, tools.online)
    if run.online is not None and tools.screening is None:
        raise BusinessError(Code.OFFLINE)
    if run.online and tools.reviewer:
        with scoped(db, claim.actor) as tx:
            ctx = _check(tx, claim)
            project = tx.project(report.project)
        run, _ = bind(run, tools.screening, project, ctx.data.tender)
        author = Writing(run, tools.author) if tools.author else None
        tools = replace(tools, author=author, reviewer=Summary(run, tools.reviewer))
    return tools, run


def persist(
    db: Database, claim: Claim, result: Report | None, run: Run | None = None, failure: str = ""
) -> None:
    """锁后复核输入和本次租约，先保存结果再结束任务。旧领取、串版或异常整笔拒绝。"""
    with scoped(db, claim.actor) as tx:
        if run:
            run.check_mode(tx)
        ctx = _check(tx, claim)
        job = _locked(tx, claim)
        target = f"任务/{job.id}"
        if result is None:
            tx.transition(
                job, "failed", failure or "请核对本机文档、排版证明和任务输入后重试。", job.progress
            )
            tx.log(uuid4(), "终审任务", target, "失败")
            return
        states = ctx.frozen.states
        if job.kind == SCAN:
            expected = replace(
                claim.report,
                status="ready",
                issues=result.issues,
                brief=result.brief,
                fallback=bool(run and run.recovery.parts),
            )
            review_state.validated(replace(ctx, old=result))
            action = "完成终审扫描"
        else:
            expected = release(claim.report, result.files)
            states = advance(states, 6, human=True, ready=True, published=True)
            action = "发布正式定稿"
        if result != expected:
            raise BusinessError(Code.REVIEW)
        saved = review_state.save(ctx, result, states)
        tx.transition(job, "succeeded", completed(action, run), 100)
        tx.log(uuid4(), action, target, "成功")
        if saved.status == "published" and ctx.unit.review(saved.project) != saved:
            raise BusinessError(Code.STALE)


def _execute(db: Database, claim: Claim, tools: Tools, keys: list[str]) -> Report:
    with _monitor(db, claim) as watch:
        ctx = _load(db, claim)
        source = review_files.inspect(ctx, claim.actor, tools, watch)
        watch.check()
        ctx = _load(db, claim)
        if claim.report.status == "processing":
            return review_files.assess(ctx, claim.report, tools)
        outputs = review_files.prepare(ctx, claim.report, source, claim.actor, tools, watch)
        for pub, content in outputs:
            watch.check()
            _load(db, claim)
            tools.storage.put(
                claim.actor, pub.artifact.key, content, review_files.MIMES[pub.format]
            )
            keys.append(pub.artifact.key)
            review_files.read(tools.storage, claim.actor, pub)
        return release(claim.report, tuple(pub for pub, _ in outputs))


def _unbound(db: Database, claim: Claim, keys: list[str]) -> bool:
    # 结束事务时连接中断，先锁回项目排除“事务已成功但客户端未收到确认”。
    with scoped(db, claim.actor) as tx:
        report = review_state.port(tx).review(claim.report.project, True)
        return bool(report and not any(f.artifact.key in keys for f in report.files))


def _discard(storage: Storage, actor: Actor, keys: list[str]) -> None:
    for key in keys:
        try:
            storage.discard(actor, key)
        except BusinessError:
            _LOG.warning('{"event":"release_candidate_cleanup_failed"}')


def _run(db: Database, claim: Claim, tools: Tools) -> None:
    keys: list[str] = []
    saving = False
    try:
        tools, run = _route(db, claim, tools)
        result = _execute(db, claim, tools, keys)
        saving = True
        persist(db, claim, result, run)
    except Exception as error:
        rolled_back = isinstance(error, BusinessError) and error.code != Code.OFFLINE
        if keys and (not saving or rolled_back or _unbound(db, claim, keys)):
            _discard(tools.storage, claim.actor, keys)
        if not isinstance(error, LeaseLost):
            if message := failure_message(error):
                persist(db, claim, None, failure=message)
            else:
                persist(db, claim, None)
        raise


def dispatch(db: Database, viewer: Actor, tools: Tools, identifier: int) -> None:
    """仅唤醒已授权队列任务，以原成员身份运行。失效不写回，不记录原始异常。"""
    try:
        claim = _claim(db, viewer, identifier)
        if claim:
            _run(db, claim, tools)
    except Exception:
        _LOG.warning('{"event":"review_not_published"}')
