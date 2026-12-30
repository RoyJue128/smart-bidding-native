# 资料库的事务适配、依赖装配和版本核对，共用会话成员检查。
# 不实现上传、数据库查询、识别或向量计算。
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Documents, Embedder, Entry, Library, Storage
from apps.api.domain.records import Transaction

BUSINESS_ZONE = timezone(timedelta(hours=8))
JOB_TYPES = {"asset_parse", "asset_index", "history_parse", "history_index"}


@dataclass(frozen=True)
class Tools:
    storage: Storage
    documents: Documents | None
    embedder: Embedder | None


def today() -> date:
    """返回本地业务时区的日期，无输入或业务异常。"""
    return datetime.now(BUSINESS_ZONE).date()


def library(tx: Transaction) -> Library:
    """输入已校验成员的事务，返回资料库端口。迁移或适配未就绪抛 OFFLINE。"""
    if not isinstance(tx, Library):
        raise BusinessError(Code.OFFLINE)
    return tx


def version(tx: Library, kind: str, identifier: int, revision: int, *, lock: bool = False) -> Entry:
    """按库、项号和版本检查最新有效项并返回。缺失、错库或旧版抛 DENIED 或 STALE。"""
    item = tx.entry(kind, identifier, lock)
    if item.kind != kind or item.id != identifier:
        raise BusinessError(Code.DENIED)
    if type(revision) is not int or item.revision != revision or revision < 1:
        raise BusinessError(Code.STALE)
    return item
