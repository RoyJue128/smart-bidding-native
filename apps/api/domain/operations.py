# 定义 M1 任务授权、私桶元数据和外发记录的独立扩展。
# 不改变基础事务签名，未提供所需扩展的实现不能执行相应动作。
from typing import Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Transaction
from apps.api.domain.workflow import Actor


@runtime_checkable
class JobOwners(Protocol):
    def job_owner(self, identifier: int) -> Actor:
        """按任务号返回同组织有效发起人，缺失或停用抛 DENIED。"""
        ...


@runtime_checkable
class FileObjects(Protocol):
    def file_object(self, identifier: int) -> tuple[int, str, int]:
        """按对象号返回所属组织、对象键与版本，无效抛 DENIED。"""
        ...


@runtime_checkable
class ModelWriter(Protocol):
    def save_model(self, value: str, revision: int) -> None:
        """同一组织设置锁下追加显式型号，保留离线偏好，冲突时拒绝。"""
        ...


@runtime_checkable
class Outbound(Protocol):
    def outbound(
        self,
        request: UUID,
        project: int,
        skill: str,
        segment: str,
        status: str,
        model: str | None = None,
    ) -> None:
        """按请求、项目和绑定型号追加实际外发事件，无返回。不能记账时事务失败。"""
        ...


class PrivateStorage(Protocol):
    def read(self, actor: Actor, org: int, key: str) -> bytes:
        """按已核对的元数据读取私桶字节，越权或不可用时抛业务异常。"""
        ...


def owner(tx: Transaction, identifier: int) -> Actor:
    """根据已授权事务和任务号返回有效发起人，缺证或跨组织抛 DENIED。"""
    if not isinstance(tx, JobOwners) or not callable(tx.job_owner):
        raise BusinessError(Code.DENIED)
    actor = tx.job_owner(identifier)
    if not isinstance(actor, Actor) or actor.org != tx.actor.org:
        raise BusinessError(Code.DENIED)
    return actor
