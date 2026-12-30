# 任务重试、取消和有界租约控制。旧版本的执行者不能发布结果。
# 不直接运行 OCR、模型或文件转换，也不接受客户端更新执行进度。
import logging
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import LAYOUT_JOB
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Job, Receipt, Transaction
from apps.api.domain.review import TASKS as REVIEW_TASKS
from apps.api.domain.workflow import STAGES, Actor, Stage
from apps.api.services import author_state, layout, review_state
from apps.api.services.audit import change, scoped
from apps.api.services.catalog import JOB_TYPES, library
from apps.api.services.match_state import MATCH_JOB
from apps.api.services.matching import task_input
from apps.api.services.tender_state import TASKS, job_input, port

INITIALIZE = "project_init"
CHECKPOINT = 50
COMPLETED = 100
_LOG = logging.getLogger(__name__)


def _current(job: Job) -> bool:
    return type(job.revision) is int and job.revision > 0 and job.current is True


def check_job(job: Job, revision: int, retry: bool) -> None:
    """输入最新任务和动作的期望版本。合法时无返回，过期或状态不允许抛 STALE 或 JOB。"""
    if type(revision) is not int or revision < 1 or job.revision != revision or not _current(job):
        raise BusinessError(Code.STALE)
    if retry:
        if job.status not in {"failed", "cancelled"} and not (
            job.status == "running" and job.expired is True
        ):
            raise BusinessError(Code.JOB)
    elif job.status not in {"queued", "running"}:
        raise BusinessError(Code.JOB)


def _retry_input(tx: Transaction, job: Job) -> None:
    if job.kind in REVIEW_TASKS:
        review_state.job_input(tx, job)
        return
    if job.kind == LAYOUT_JOB:
        layout.job_input(tx, job)
        return
    if job.kind in author_state.TASKS:
        author_state.job_input(tx, job)
        return
    if job.kind == MATCH_JOB:
        task_input(tx, job)
        return
    if job.kind in TASKS:
        job_input(port(tx), job)
        return
    if job.kind not in JOB_TYPES:
        _inputs(tx, job)
        return
    item = library(tx).job_entry(job.id, True)
    if item.job != job.id or not job.kind.startswith(item.kind + "_"):
        raise BusinessError(Code.STALE)


def control(
    db: Database, actor: Actor, identifier: int, request: UUID, revision: int, retry: bool
) -> Receipt:
    """输入当前成员、任务及动作，返回原任务新版本。无权、失效或重复内容不符时拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        job = tx.job(identifier, True)
        check_job(job, revision, retry)
        if retry:
            owner(tx, identifier)
            _retry_input(tx, job)
        status, step = ("queued", "等待续接") if retry else ("cancelled", "已取消")
        tx.transition(job, status, step, job.progress)
        return {"id": identifier, "revision": revision + 1}

    return change(
        db,
        actor,
        request,
        "重试任务" if retry else "取消任务",
        f"任务/{identifier}",
        revision,
        perform,
    )


def publishable(job: Job, lease: int) -> bool:
    """按任务和领取版本返回是否可发布，租约到期或输入变更均返回假，不抛异常。"""
    return (
        type(lease) is int
        and lease > 0
        and _current(job)
        and job.expired is False
        and job.revision == lease
        and job.status == "running"
    )


def _inputs(tx: Transaction, job: Job, expected: int | None = None) -> Job:
    # 取项目锁之前读取的 current 可能已失效。锁定后在同一事务再次核对输入版本。
    if job.kind != INITIALIZE or job.project is None:
        raise BusinessError(Code.JOB)
    project = tx.project(job.project, True)
    if project.id != job.project or (expected is not None and project.revision != expected):
        raise BusinessError(Code.STALE)
    if len(project.states) != STAGES or any(not isinstance(s, Stage) for s in project.states):
        raise BusinessError(Code.JOB)
    fresh = tx.job(job.id, True)
    if fresh != job or not _current(fresh):
        raise BusinessError(Code.STALE)
    return fresh


def enqueue_initial(tx: Transaction, project: int, revision: int, request: UUID) -> int:
    """按本次事务的发起人和已创建的项目版本入队，返回任务号。缺少有效证明时回滚。"""
    identifier = tx.enqueue(project, revision, request, INITIALIZE)
    job = tx.job(identifier, True)
    if (
        job.id != identifier
        or job.project != project
        or job.status != "queued"
        or owner(tx, identifier) != tx.actor
    ):
        raise BusinessError(Code.DENIED)
    _inputs(tx, job, revision)
    return identifier


def _claim(db: Database, actor: Actor, identifier: int) -> int | None:
    with scoped(db, actor) as tx:
        job = tx.job(identifier, True)
        if job.kind != INITIALIZE or job.status != "queued" or not _current(job):
            return None
        _inputs(tx, job)
        if owner(tx, identifier) != actor:
            raise BusinessError(Code.DENIED)
        tx.transition(job, "running", "核对阶段清单", max(job.progress, CHECKPOINT))
        tx.log(uuid4(), "领取任务", f"任务/{identifier}", "成功")
        return job.revision + 1


def _finish(db: Database, actor: Actor, identifier: int, lease: int, *, failed: bool) -> None:
    with scoped(db, actor) as tx:
        job = tx.job(identifier, True)
        if not publishable(job, lease):
            return
        fresh = _inputs(tx, job)
        if owner(tx, identifier) != actor:
            raise BusinessError(Code.DENIED)
        if failed:
            tx.transition(fresh, "failed", "初始化未完成，请重试。", fresh.progress)
            tx.log(uuid4(), "初始化项目", f"项目/{fresh.project}", "失败")
            return
        tx.transition(fresh, "succeeded", "项目空间已创建", COMPLETED)
        tx.log(uuid4(), "初始化项目", f"项目/{fresh.project}", "成功")


def initialize(db: Database, actor: Actor, identifier: int) -> None:
    """以已核实的原发起人领取并完成初始化，无返回。停用、越权或输入失效拒绝写入。"""
    lease = _claim(db, actor, identifier)
    if lease is None:
        return
    try:
        _finish(db, actor, identifier, lease, failed=False)
    except BusinessError as error:
        if error.code == Code.OFFLINE:
            _finish(db, actor, identifier, lease, failed=True)
        raise


def dispatch(db: Database, viewer: Actor, identifier: int) -> None:
    """按现有排队号通知调度，查看者只用于定位。失败留给原任务恢复，不向响应抛出。"""
    try:
        with scoped(db, viewer) as tx:
            task = tx.job(identifier)
            if task.status != "queued" or task.kind != INITIALIZE or not _current(task):
                return
            initiator = owner(tx, identifier)
        initialize(db, initiator, identifier)
    except BusinessError:
        _LOG.warning('{"event":"initialization_not_completed"}')
    except Exception:
        # 响应已交付，不能在服务日志里暴露底层异常或任务输入。
        _LOG.error('{"event":"initialization_unavailable"}')
