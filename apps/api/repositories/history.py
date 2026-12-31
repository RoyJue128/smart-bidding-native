# 映射两库各自的列名及版本化数据。两种历史来源走同一投影，原始正文绝不入表。
# 仅读写本组织的当前记录，原件对象生命周期和任务绑定由资料仓储维护。
from dataclasses import asdict
from typing import LiteralString

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry
from apps.api.repositories.core import Scoped

ENTRY = TypeAdapter(Entry)
TABLES = {"asset": "kb_assets", "history": "history_bids"}
ASSET: LiteralString = """
    select jsonb_build_object('kind','asset','id',t.id,'title',t.title,'mime',t.mime,
        'file_id',t.file_id,'file_revision',f.revision,'revision',t.version,'job',t.job_id,
        'status',t.ocr_review_status,'pages',t.pages,'category',t.asset_type,
        'fields',t.field_values,'blocks',t.reusable_blocks)
    from public.kb_assets t """
HISTORY: LiteralString = """
    select jsonb_build_object('kind','history','id',t.id,'title',t.title,'mime',t.mime,
        'file_id',t.file_id,'file_revision',f.revision,'revision',t.version,'job',t.job_id,
        'status',t.status,'pages',t.pages,'source',t.source_kind,'outcome',t.bid_outcome,
        'bid_code',t.bid_code,'submitted_at',t.submitted_at,'project',t.project_id,
        'sanitized',t.sanitized_legacy_entities,'blocks',t.reusable_blocks)
    from public.history_bids t """
SCOPE: LiteralString = """
    join public.file_objects f on (t.org_id,t.file_id)=(f.org_id,f.id)
    where t.org_id=%s and t.active and f.active """


def table_for(kind: str) -> str:
    """按资料类别得到受信表名，非法类别拒绝。"""
    if kind not in TABLES:
        raise BusinessError(Code.BAD)
    return TABLES[kind]


def _select(kind: str) -> LiteralString:
    table_for(kind)
    return (ASSET if kind == "asset" else HISTORY) + SCOPE


class Catalog(Scoped):
    def prune_certificates(self) -> int:
        """只撤下本组织跨日失效的当前证照索引，返回删除的块数。原件和版本绑定不变。"""
        rows = self.conn.execute(
            """delete from public.knowledge_embeddings e using public.kb_assets a
               where e.org_id=%s and e.source_type='asset'
                 and (e.org_id,e.source_id,e.source_version)=(a.org_id,a.id,a.version)
                 and a.asset_type in ('company','qualification')
                 and not private.certificate_current(a.structured_meta->>'expires')""",
            (self.actor.org,),
        )
        return rows.rowcount

    def entries(self, kind: str) -> list[Entry]:
        """按库取当前组织可见条目，最新在前，解析或读库异常中止事务。"""
        if kind == "asset":
            self.prune_certificates()
        rows = self.conn.execute(_select(kind) + "order by t.id desc", (self.actor.org,))
        return [ENTRY.validate_python(row[0]) for row in rows]

    def entry(self, kind: str, identifier: int, lock: bool = False) -> Entry:
        """按库和编号取当前项，写入可加行锁。不存在或组织不符抛 DENIED。"""
        if kind == "asset" and not lock:
            self.prune_certificates()
        query = _select(kind) + "and t.id=%s"
        if lock:
            query += " for update of t"
        row = self.conn.execute(query, (self.actor.org, identifier)).fetchone()
        if not row:
            raise BusinessError(Code.DENIED)
        return ENTRY.validate_python(row[0])

    def _node(self, category: str) -> int:
        self.conn.execute(
            """insert into public.kb_nodes(org_id,category_tab,title)
               values (%s,%s,%s) on conflict do nothing""",
            (self.actor.org, category, category),
        )
        row = self.conn.execute(
            """select id from public.kb_nodes where org_id=%s
               and category_tab=%s and parent_id is null""",
            (self.actor.org, category),
        ).fetchone()
        if not row or type(row[0]) is not int:
            raise BusinessError(Code.STALE)
        return row[0]

    def _columns(self, item: Entry, key: str, file_id: int) -> dict[str, object]:
        fields: dict[str, object] = {
            "title": item.title,
            "mime": item.mime,
            "file_id": file_id,
            "storage_path": key,
            "version": item.revision,
            "pages": item.pages,
            "job_id": item.job,
            "reusable_blocks": Jsonb([asdict(block) for block in item.blocks]),
        }
        if item.kind == "history":
            if item.blocks and not item.sanitized:
                raise BusinessError(Code.BAD)
            fields.update(
                source_kind=item.source,
                bid_outcome=item.outcome,
                bid_code=item.bid_code,
                submitted_at=item.submitted_at,
                project_id=item.project,
                status=item.status,
                sanitized_legacy_entities=item.sanitized,
            )
        else:
            fields.update(
                node_id=self._node(item.category),
                asset_type=item.category,
                ocr_review_status=item.status,
                structured_meta=Jsonb({field.name: field.value for field in item.fields}),
                field_values=Jsonb([asdict(field) for field in item.fields]),
            )
        return fields
