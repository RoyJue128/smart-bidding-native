# 写入已核准的本地向量。查询先按组织和来源资格过滤，再合并关键词和余弦距离排名。
# 这里只返回代号，不能向接口泄露向量、原始正文或其他组织命中数量。
import math

from pydantic import TypeAdapter

from apps.api.clients.embeddings import MODEL_ID
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry, Hit, Vector
from apps.api.repositories.history import Catalog, table_for

DIMENSION = 1536
MAX_HITS = 30
ROW = TypeAdapter(tuple[str, int, int, int])
# 先物化授权集合，防止全库近似搜索在过滤前截断。小库对候选做精确余弦排名。
RANK = """), ranked as (
    select source_type,source_id,source_version,chunk_index,
           strpos(lower(content_excerpt),lower(%(keyword)s)) as position,
           embedding <=> %(vector)s::vector as distance
      from candidates
)
select source_type,source_id,source_version,chunk_index
from ranked order by (position>0) desc,distance,source_type,source_id,chunk_index
limit %(limit)s"""
_SEARCH = (
    """
with candidates as materialized (
    select e.source_type,e.source_id,e.source_version,e.chunk_index,e.content_excerpt,e.embedding
    from public.knowledge_embeddings e join private.eligible_sources s
      on (s.org_id,s.kind,s.id,s.version)=(e.org_id,e.source_type,e.source_id,e.source_version)
    where e.org_id=%(org)s and e.model_id=%(model)s
        and (%(kind)s='all' or e.source_type=%(kind)s)
"""
    + RANK
)


def _vector(values: Vector) -> str:
    if (
        len(values) != DIMENSION
        or not any(values)
        or not all(type(v) in {float, int} and math.isfinite(v) and abs(v) <= 1e10 for v in values)
    ):
        raise BusinessError(Code.BAD)
    return "[" + ",".join(str(v) for v in values) + "]"


class Vectors(Catalog):
    def unindex(self, kind: str, identifier: int) -> None:
        """按当前组织、类别和编号同步清除所有版本索引，无返回。未知类别拒绝。"""
        table_for(kind)
        if kind == "history":
            # 与章节写入对该历史原件取得的共享锁互斥，避免核对完页码后被并发撤下。
            self.conn.execute(
                "select id from public.history_bids where org_id=%s and id=%s for update",
                (self.actor.org, identifier),
            )
        self.conn.execute(
            """delete from public.knowledge_embeddings
               where org_id=%s and source_type=%s and source_id=%s""",
            (self.actor.org, kind, identifier),
        )

    def index_entry(self, item: Entry, vectors: tuple[Vector, ...]) -> None:
        """按当前快照顺序写入已复核块和向量。非法内容、旧版本或未清洗时拒绝。"""
        if self.entry(item.kind, item.id, True) != item:
            raise BusinessError(Code.STALE)
        if item.status != "ready" or (item.kind == "history" and not item.sanitized):
            raise BusinessError(Code.DENIED)
        if not item.blocks or len(vectors) != len(item.blocks):
            raise BusinessError(Code.BAD)
        self.prune_certificates()
        # 锁后用同一条语句复核业务日期并原子写入全组。跨日失效时仍允许复核结果留档。
        self.conn.execute(
            """insert into public.knowledge_embeddings (
                   org_id,source_type,source_id,source_version,chunk_index,content_excerpt,
                   embedding,model_id)
               select s.org_id,s.kind,s.id,s.version,chunk.n-1,chunk.body,chunk.vec::vector,%s
               from private.indexable_sources s
               cross join unnest(%s::text[],%s::text[]) with ordinality as chunk(body,vec,n)
               where (s.org_id,s.kind,s.id,s.version)=(%s,%s,%s,%s)""",
            (
                MODEL_ID,
                [block.text for block in item.blocks],
                [_vector(vector) for vector in vectors],
                self.actor.org,
                item.kind,
                item.id,
                item.revision,
            ),
        )

    def search(self, kind: str, keyword: str, vector: Vector, limit: int) -> list[Hit]:
        """按来源、关键词、查询向量和上限返回可用块引用。非法查询抛 BAD。"""
        if (
            kind not in {"asset", "history", "all"}
            or not 1 <= limit <= MAX_HITS
            or not keyword.strip()
        ):
            raise BusinessError(Code.BAD)
        encoded = _vector(vector)
        self.prune_certificates()
        rows = self.conn.execute(
            _SEARCH,
            {
                "org": self.actor.org,
                "model": MODEL_ID,
                "kind": kind,
                "keyword": keyword,
                "vector": encoded,
                "limit": limit,
            },
        )
        return [Hit(*ROW.validate_python(row, strict=True)) for row in rows]
