# 向接入层提供已授权的读操作与公开类型。
# 不接收组织筛选参数，不暴露任何数据源地址。
from dataclasses import replace

from apps.api.domain.errors import BusinessError as BusinessError
from apps.api.domain.errors import Code as Code
from apps.api.domain.online import INPUT_HINT
from apps.api.domain.operations import FileObjects, PrivateStorage
from apps.api.domain.records import Database as Database
from apps.api.domain.records import Job as Job
from apps.api.domain.records import Project as Project
from apps.api.domain.records import Receipt as Receipt
from apps.api.domain.records import Record as Record
from apps.api.domain.records import Settings as Settings
from apps.api.domain.records import Transaction
from apps.api.domain.workflow import Actor as Actor
from apps.api.domain.workflow import check_object
from apps.api.services.audit import scoped


def list_projects(db: Database, actor: Actor, keyword: str, status: str) -> list[Project]:
    """按有效成员和筛选条件返回项目，成员失效抛 SESSION。"""
    with scoped(db, actor) as tx:
        return tx.projects(keyword, status)


def _display(job: Job) -> Job:
    if (
        job.kind in {"tender_package", "tender_addendum"}
        and job.status == "failed"
        and job.progress == 10
        and job.step == INPUT_HINT
    ):
        return replace(job, step="部分条款未能安全处理，请重试原任务并核对待复核条款。")
    return job


def list_jobs(db: Database, actor: Actor) -> list[Job]:
    """输入有效成员，返回本组织任务，停用抛 SESSION。"""
    with scoped(db, actor) as tx:
        return [_display(job) for job in tx.jobs()]


def get_job(db: Database, actor: Actor, identifier: int) -> Job:
    """按任务号读取进度，越权抛 DENIED。"""
    with scoped(db, actor) as tx:
        return _display(tx.job(identifier))


def records(db: Database, actor: Actor, outbound: bool, days: int) -> list[Record]:
    """按类型和天数读取组织台账，停用抛 SESSION。"""
    with scoped(db, actor) as tx:
        return tx.records(outbound, days)


def mode(db: Database, actor: Actor, configured: bool = False) -> Settings:
    """返回成员所在组织的引擎状态与偏好，停用抛 SESSION。"""
    with scoped(db, actor) as tx:
        state = tx.settings()
        return replace(state, connected=configured and not state.offline)


def file_binding(db: Database, actor: Actor, identifier: int, revision: int) -> tuple[int, str]:
    """根据成员、文件号和预期版本返回私桶绑定，未授权、无效或版本不符拒绝。"""
    with scoped(db, actor) as tx:
        return bound_file(tx, identifier, revision)


def bound_file(tx: Transaction, identifier: int, revision: int) -> tuple[int, str]:
    """在调用者的同一事务核对有效私桶绑定。跨组织、旧版本和无效对象拒绝。"""
    if type(identifier) is not int or identifier < 1 or type(revision) is not int or revision < 1:
        raise BusinessError(Code.BAD)
    if not isinstance(tx, FileObjects) or not callable(tx.file_object):
        raise BusinessError(Code.DENIED)
    metadata = tx.file_object(identifier)
    if not isinstance(metadata, tuple) or len(metadata) != 3:
        raise BusinessError(Code.DENIED)
    org, key, version = metadata
    check_object(tx.actor, org, key)
    if type(version) is not int or version != revision:
        raise BusinessError(Code.STALE)
    return org, key


def read_object(
    db: Database, actor: Actor, storage: PrivateStorage, identifier: int, revision: int
) -> bytes:
    """按已认证成员、文件号和预期版本读内部字节，停用、越权、旧版或存储故障拒绝。"""
    org, key = file_binding(db, actor, identifier, revision)
    content = storage.read(actor, org, key)
    # 签名在服务内消费。跨过存储调用后再验证，防止撤下的旧版本继续交付。
    if file_binding(db, actor, identifier, revision) != (org, key):
        raise BusinessError(Code.STALE)
    return content
