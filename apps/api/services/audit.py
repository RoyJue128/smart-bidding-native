# 为单个用户动作绑定身份、幂等回执、事务和审计。
# 只保留请求的摘要与代号，绝不记录正文。
import hashlib
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.workflow import Actor


class UnavailableAction(BusinessError):
    """已核实用户能访问目标，但本次动作未开放。审计可使用已验证的目标代号。"""

    def __init__(self) -> None:
        super().__init__(Code.DENIED)


@contextmanager
def scoped(db: Database, actor: Actor) -> Iterator[Transaction]:
    """以会话成员开启同组织事务。归属改变时拒绝，异常时自动回滚。"""
    with db.begin(actor.uid) as tx:
        if tx.actor != actor:
            raise BusinessError(Code.SESSION)
        yield tx


def change(
    db: Database,
    actor: Actor,
    request: UUID,
    action: str,
    target: str,
    payload: object,
    perform: Callable[[Transaction], Receipt],
    *,
    prepare: Callable[[], None] | None = None,
) -> Receipt:
    """输入身份、请求及写动作，返回幂等回执。冲突或业务拒绝先回滚再记录拒绝。"""
    material = json.dumps([action, target, payload], sort_keys=True, allow_nan=False)
    fingerprint = hashlib.sha256(material.encode()).hexdigest()
    try:
        if prepare is not None:
            # 实物核对耗时，不占用写锁。预读回执后仍由下方正式事务裁决并发。
            with scoped(db, actor) as check:
                previous = check.before(request, fingerprint)
            if previous is not None:
                return previous
            prepare()
        with scoped(db, actor) as tx:
            existing = tx.before(request, fingerprint)
            if existing is not None:
                return existing
            result = perform(tx)
            tx.receipt(request, fingerprint, result)
            label = target or "项目/"
            if label.endswith("/"):
                label += str(result["id"])
            tx.log(request, action, label, "成功")
            return result
    except BusinessError as exc:
        if exc.code in {Code.OFFLINE, Code.SESSION}:
            raise
        with scoped(db, actor) as record:
            # 对未获授权的对象只记录类别，不能把外部枚举的编号写进本组织台账。
            unknown = exc.code == Code.DENIED and not isinstance(exc, UnavailableAction)
            safe = target.partition("/")[0] if unknown else target
            record.log(request, action, safe or "项目", "已拒绝")
        raise
