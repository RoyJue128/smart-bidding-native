# 在同一进程复用经校验的本地嵌入适配器，查询与入库通过同一向量边界。
# 仓储完成组织过滤与关键词、向量两路排名合并，这里重新核对有效版本和内容。
import math
from dataclasses import dataclass

from apps.api.domain.certificates import warnings
from apps.api.domain.clean_blocks import eligible
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Embedder, Hit, Library, Rules, Vector
from apps.api.domain.records import Database
from apps.api.domain.workflow import Actor
from apps.api.services.audit import scoped
from apps.api.services.catalog import library, today

DIMENSION = 1536


@dataclass(frozen=True)
class Match:
    kind: str
    id: int
    revision: int
    page: int
    text: str


def embed(model: Embedder | None, text: str) -> Vector:
    """输入本机适配器和授权文本，返回 1536 维向量。未就绪、空向量或非有限值拒绝。"""
    if model is None or not text.strip():
        raise BusinessError(Code.OFFLINE)
    vector = model.embed(text)
    if not isinstance(vector, tuple) or len(vector) != DIMENSION:
        raise BusinessError(Code.OFFLINE)
    if not all(type(value) in {int, float} and math.isfinite(value) for value in vector):
        raise BusinessError(Code.OFFLINE)
    if not any(vector):
        raise BusinessError(Code.OFFLINE)
    return vector


def _match(tx: Library, hit: Hit, kind: str, rules: Rules) -> Match | None:
    if hit.kind not in ("history", "asset") or kind not in ("all", hit.kind):
        raise BusinessError(Code.DENIED)
    item = tx.entry(hit.kind, hit.id)
    if (
        item.kind != hit.kind
        or item.id != hit.id
        or item.revision != hit.revision
        or not eligible(item)
    ):
        return None
    if item.kind == "asset" and warnings(item, rules, today())[0] == "expired":
        return None
    if type(hit.index) is not int or not 0 <= hit.index < len(item.blocks):
        return None
    block = item.blocks[hit.index]
    return Match(item.kind, item.id, item.revision, block.page, block.text)


def retrieve(
    db: Database,
    actor: Actor,
    model: Embedder | None,
    keyword: str,
    kind: str = "all",
    limit: int = 10,
) -> list[Match]:
    """按成员和关键词取当前可召回片段。范围非法、成员失效或模型缺失抛业务异常。"""
    term = keyword.strip()
    if not 1 <= len(term) <= 120 or kind not in ("all", "asset", "history") or not 1 <= limit <= 30:
        raise BusinessError(Code.BAD)
    with scoped(db, actor) as unit:
        library(unit)
    vector = embed(model, term)
    with scoped(db, actor) as unit:
        tx = library(unit)
        rules = tx.rules()
        hits = tx.search(kind, term, vector, limit)
        matches = (_match(tx, hit, kind, rules) for hit in dict.fromkeys(hits))
        return [match for match in matches if match is not None][:limit]
