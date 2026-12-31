# 封装项目当前版及其招标快照的一致性检查，归属只来自有效成员事务。
# 这里只校验端口和上下文，不执行 OCR 或替用户推进阶段。
from dataclasses import dataclass
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Documents, Storage
from apps.api.domain.online import Online
from apps.api.domain.operations import owner
from apps.api.domain.records import Job, Project, Receipt, Transaction
from apps.api.domain.tenders import Extractor, Splitter, Tender, Tenders
from apps.api.domain.workflow import States, after_change
from apps.api.services.screening import Screening

TASKS = {"tender_scan": "scanning", "tender_package": "decomposing", "tender_addendum": "updating"}


@dataclass(frozen=True)
class Inputs:
    storage: Storage
    documents: Documents | None
    splitter: Splitter | None
    extractor: Extractor | None
    online: Online | None = None
    screening: Screening | None = None


def port(unit: Transaction) -> Tenders:
    """取当前事务的招标端口，适配缺失时抛 OFFLINE。"""
    if not isinstance(unit, Tenders):
        raise BusinessError(Code.OFFLINE)
    return unit


def snapshot(
    tx: Tenders, identifier: int, revision: int | None, *, lock: bool = True
) -> tuple[Project, Tender]:
    """按项目和可选版本读取同组织快照，跨组织或失效抛 DENIED、STALE。"""
    project = tx.project(identifier, lock)
    if project.id != identifier or project.status not in {"drafting", "review"}:
        raise BusinessError(Code.DENIED)
    if revision is not None and project.revision != revision:
        raise BusinessError(Code.STALE)
    state = tx.tender(identifier, lock)
    if state is None:
        return project, Tender(identifier, project.revision, "empty", ())
    if state.project != identifier or state.revision != project.revision:
        raise BusinessError(Code.STALE)
    return project, state


def job_input(tx: Tenders, job: Job) -> tuple[Project, Tender]:
    """按锁定任务读取当前项目快照，目标已变或任务已撤销时拒绝。"""
    if job.kind not in TASKS or job.project is None or job.current is not True:
        raise BusinessError(Code.STALE)
    project, state = snapshot(tx, job.project, None)
    if state.job != job.id or state.status != TASKS[job.kind] or not state.documents:
        raise BusinessError(Code.STALE)
    if tx.job(job.id, True) != job:
        raise BusinessError(Code.STALE)
    return project, state


def save_result(
    tx: Tenders, project: Project, previous: Tender, result: Tender, states: States
) -> None:
    """用锁定的项目和条款快照写入复核或解析结果。项目错配、保存不一致抛 STALE。"""
    if (
        previous.project != project.id
        or result.project != project.id
        or previous.revision != project.revision
    ):
        raise BusinessError(Code.STALE)
    # 上传记录、待核差异和任务进度均不改变生效条款。
    revised = after_change(project.states, 1, states, changed=previous.clauses != result.clauses)
    if tx.save_tender(result, revised) != result:
        raise BusinessError(Code.STALE)


def enqueue(tx: Tenders, state: Tender, states: States, request: UUID, kind: str) -> Receipt:
    """保存工作版本并原子排队，返回已核对发起人和输入的回执。缺证据拒绝。"""
    saved = tx.save_tender(state, states, request, kind)
    if not saved.job or saved.revision != state.revision or saved.project != state.project:
        raise BusinessError(Code.STALE)
    job = tx.job(saved.job, True)
    if job.status != "queued" or job.kind != kind or owner(tx, job.id) != tx.actor:
        raise BusinessError(Code.DENIED)
    if job_input(tx, job)[1] != saved:
        raise BusinessError(Code.STALE)
    return {"id": saved.project, "revision": saved.revision, "job": job.id}


def require_stage(unit: Transaction, project: Project, number: int) -> None:
    """按项目和阶段核查未决补遗，防止通过旧确认进入下游。未放行抛 STAGE。"""
    if isinstance(unit, Tenders):
        state = unit.tender(project.id)
        if not state or state.project != project.id or state.revision != project.revision:
            raise BusinessError(Code.STAGE)
        allowed = {"ready", "updating", "review_delta"} if number == 1 else {"ready"}
        if not state.package or not state.documents or state.status not in allowed:
            raise BusinessError(Code.STAGE)
