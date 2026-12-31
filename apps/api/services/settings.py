# 管理组织离线偏好。部署环境是否有真实引擎由服务端另判。
# 任何偏好都不能补足缺失的凭据，也不开放网页密钥输入。
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import DEFAULT_MODEL, MODELS
from apps.api.domain.online import Model as Model
from apps.api.domain.operations import ModelWriter
from apps.api.domain.records import Database, Receipt, Settings, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import change, scoped


def save(db: Database, actor: Actor, request: UUID, revision: int, offline: bool) -> Receipt:
    """以当前版本追加组织离线设置，返回新版本，过期抛 STALE。"""

    def perform(tx: Transaction) -> Receipt:
        if tx.settings(lock=True).revision != revision:
            raise BusinessError(Code.STALE)
        tx.save_mode(offline, revision + 1)
        return {"revision": revision + 1}

    return change(db, actor, request, "切换离线模式", "设置/离线", [revision, offline], perform)


@dataclass(frozen=True)
class ModelChoice:
    revision: int
    model: Model
    source: Literal["organization", "server"]


def effective(setting: Settings, default: str = DEFAULT_MODEL) -> Model:
    """从组织显式选择或已校验服务配置取得本次型号。未知型号禁止调用。"""
    for name in MODELS:
        if name == (default if setting.selected_model is None else setting.selected_model):
            return name
    raise BusinessError(Code.OFFLINE)


def choice(db: Database, actor: Actor, default: str) -> ModelChoice:
    """返回组织当前设置版本、使用的型号与来源，不读取或回显任何凭据。"""
    with scoped(db, actor) as tx:
        state = tx.settings()
        source: Literal["organization", "server"] = (
            "organization" if state.selected_model else "server"
        )
        return ModelChoice(state.revision, effective(state, default), source)


def select(db: Database, actor: Actor, request: UUID, revision: int, model: Model) -> Receipt:
    """按共用的设置版本写入显式型号和审计，返回新版本。冲突、越权或非法型号拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        if model not in MODELS:
            raise BusinessError(Code.BAD)
        if tx.settings(lock=True).revision != revision:
            raise BusinessError(Code.STALE)
        if not isinstance(tx, ModelWriter):
            raise BusinessError(Code.OFFLINE)
        tx.save_model(model, revision + 1)
        return {"revision": revision + 1}

    return change(db, actor, request, "选择模型", "设置/模型", [revision, model], perform)
