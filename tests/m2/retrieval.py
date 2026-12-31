"""用同词不同向量和相关项、干扰项验证向量参与排序，再通过正式混合检索核对。
只读受限仓储，不把返回正文、嵌入向量或成员身份写入结果。
"""

from math import fsum, isfinite, sqrt
from uuid import UUID

from apps.api.domain.library import Embedder, Hit, Library, Vector
from tests.m2.service import Group
from tests.m2.wire import SEARCH, Asset, denied, hits

DIMENSIONS = 1536
QUERY = "设备坏了怎么维修"
NO_MATCH = "ZXQ-VERIFY-NO-TERM"


def _cosine(first: Vector, second: Vector) -> float:
    dot = fsum(x * y for x, y in zip(first, second, strict=True))
    return dot / sqrt(fsum(x * x for x in first) * fsum(y * y for y in second))


def _vector(engine: Embedder, text: str) -> Vector:
    vector = engine.embed(text)
    assert len(vector) == DIMENSIONS and any(vector)
    assert all(isfinite(value) for value in vector)
    return vector


def _texts(group: Group, candidate: Asset) -> str:
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Library)
        item = tx.entry("asset", candidate.id)
        assert item.revision == candidate.revision and item.status == "ready" and item.blocks
        content = "\n".join(block.text for block in item.blocks)
        assert NO_MATCH not in content and QUERY not in content
        return content


def _rank(group: Group, uid: UUID, vector: Vector) -> list[Hit]:
    with group.db.begin(uid) as tx:
        assert isinstance(tx, Library)
        rows = tx.search("asset", NO_MATCH, vector, 1)
        assert len(rows) <= 1
        return rows


def retrieval(group: Group, engine: Embedder, target: Asset, distractor: Asset) -> None:
    """检查表示维度与排序、同组织复用、跨组织零召回及接口边界。无法验证即失败。"""
    query = _vector(engine, QUERY)
    useful = _vector(engine, _texts(group, target))
    noise = _vector(engine, _texts(group, distractor))
    assert _cosine(query, useful) > _cosine(query, noise)
    for vector, item in ((useful, target), (noise, distractor), (query, target)):
        rows = _rank(group, group.peer_uid, vector)
        assert len(rows) == 1
        hit = rows[0]
        assert hit.id == item.id and hit.revision == item.revision
        assert not _rank(group, group.other_uid, vector)
    for term in (QUERY, "机械故障检修"):
        results = hits(group.peer, term, "asset", 1)
        assert len(results) == 1 and results[0].id == target.id
        assert results[0].revision == target.revision
        assert not hits(group.other, term, "all")
    for limit in (0, 31):
        response = group.first.get(SEARCH, params={"keyword": QUERY, "limit": limit})
        denied(response, 422, "INVALID_REQUEST")
    assert hits(group.peer, QUERY, "all", 30)
