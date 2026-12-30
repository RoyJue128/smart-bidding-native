# 管理组织离线偏好。部署环境是否有真实引擎由服务端另判。
# 任何偏好都不能补足缺失的凭据，也不开放网页密钥输入。
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import change


def save(db: Database, actor: Actor, request: UUID, revision: int, offline: bool) -> Receipt:
    """以当前版本追加组织离线设置，返回新版本，过期抛 STALE。"""

    def perform(tx: Transaction) -> Receipt:
        if tx.settings(lock=True).revision != revision:
            raise BusinessError(Code.STALE)
        tx.save_mode(offline, revision + 1)
        return {"revision": revision + 1}

    return change(db, actor, request, "切换离线模式", "设置/离线", [revision, offline], perform)
