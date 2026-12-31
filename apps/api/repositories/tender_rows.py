# 按原文锚点和业务内容指纹复用条款。仅将当前快照有序引用投影到六张底表。
# 不按文本猜测补遗指向，也不从其他项目或其他标包补齐缺失内容。
import hashlib
import json
from dataclasses import asdict, replace

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Clause, Tender
from apps.api.domain.workflow import States
from apps.api.repositories.tender_files import TenderFiles

_STATE = TypeAdapter(Tender)
_CLAUSES = TypeAdapter(tuple[Clause, ...])
# 新增行和已有行在同一 SQL 快照各自返回编号，避免并发或逐行往返导致条款顺序变化。
_PUBLISH = """
with input as materialized (
    select member->'item' as c,member->'item'->'line' as a,
           member->>'hash' as digest, position-1 as pos
    from jsonb_array_elements(%(rows)s) with ordinality as items(member,position)
), added as (
    insert into public.tender_clauses (
       org_id,project_id,doc_id,clause_ref,package_ref,section_group,table_key,
       chapter,clause_no,page_no,anchor,is_star_clause,confidence,requirement_text,
       structured_constraint,source_type,confirmed,fingerprint)
    select %(org)s,%(project)s,(c->>'document')::bigint,c->>'id',a->>'package',c->>'section',
       c->>'table',a->>'chapter',a->>'number',(a->>'page')::int,a,(c->>'star')::boolean,
       (c->>'confidence')::numeric,c->>'text',c-'line'-'text',c->>'source',
       (c->>'confirmed')::boolean,digest
    from input on conflict do nothing returning id,fingerprint
), resolved as (
    select i.pos,coalesce(old.id,new.id) as id
    from input i left join added new on new.fingerprint=i.digest
    left join public.tender_clauses old on
        (old.org_id,old.project_id,old.doc_id,old.clause_ref,old.fingerprint)=
        (%(org)s,%(project)s,(i.c->>'document')::bigint,i.c->>'id',i.digest)
)
insert into private.tender_members(org_id,project_id,snapshot_id,clause_id,position)
select %(org)s,%(project)s,%(snapshot)s,id,pos from resolved"""
_TEMPLATES = """
insert into public.tender_official_templates
    (org_id,project_id,doc_id,template_code,template_name,storage_path,field_schema)
select c.org_id,c.project_id,c.doc_id,c.anchor->>'ref',c.anchor->>'template',
       d.storage_path,jsonb_build_object('fields',c.anchor->'fields','node',c.anchor->'node',
          'page',c.page_no,'bbox',c.anchor->'bbox','ref',c.clause_ref)
from private.tender_members m join public.tender_clauses c
   on (c.org_id,c.project_id,c.id)=(m.org_id,m.project_id,m.clause_id)
join public.tender_documents d on (d.org_id,d.project_id,d.id)=(c.org_id,c.project_id,c.doc_id)
where m.org_id=%s and m.snapshot_id=%s and c.table_key='templates'
   and c.anchor->>'template'<>''
on conflict do nothing"""


def _member(clause: Clause) -> dict[str, object]:
    value = asdict(clause)
    # 未回退时沿用旧指纹，避免升级后仅推进版本就复制条款并改变证据行号。
    fields = value if clause.fallback else {k: v for k, v in value.items() if k != "fallback"}
    raw = json.dumps(fields, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {"hash": hashlib.sha256(raw).hexdigest(), "item": value}


class TenderRows(TenderFiles):
    def tender(self, project: int, lock: bool = False) -> Tender | None:
        """按项目号返回当前快照，无原件返回空。请求锁时锁项目，组织或绑定不符拒绝。"""
        self.project(project, lock)
        row = self.conn.execute(
            """select id,details from private.tender_snapshots
               where org_id=%s and project_id=%s order by revision desc,id desc limit 1""",
            (self.actor.org, project),
        ).fetchone()
        if not row:
            return None
        state = _STATE.validate_python(row[1])
        rows = self.conn.execute(
            """select c.structured_constraint||jsonb_build_object(
                       'line',c.anchor,'text',c.requirement_text)
               from private.tender_members m join public.tender_clauses c
                on (m.org_id,m.project_id,m.clause_id)=(c.org_id,c.project_id,c.id)
               where m.org_id=%s and m.project_id=%s and m.snapshot_id=%s order by m.position""",
            (self.actor.org, project, row[0]),
        )
        return replace(state, clauses=_CLAUSES.validate_python([r[0] for r in rows]))

    def _snapshot(self, state: Tender, states: States) -> None:
        row = self.conn.execute(
            """insert into private.tender_snapshots
               (org_id,project_id,revision,phase,selected_package,details,states,actor_id)
               values (%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (
                self.actor.org,
                state.project,
                state.revision,
                state.status,
                state.package,
                Jsonb(asdict(replace(state, clauses=()))),
                list(states),
                self.actor.uid,
            ),
        ).fetchone()
        if not row or type(row[0]) is not int:
            raise BusinessError(Code.OFFLINE)
        if not state.clauses:
            return
        result = self.conn.execute(
            _PUBLISH,
            {
                "org": self.actor.org,
                "project": state.project,
                "snapshot": row[0],
                "rows": Jsonb([_member(item) for item in state.clauses]),
            },
        )
        if result.rowcount != len(state.clauses):
            raise BusinessError(Code.STALE)
        self.conn.execute(_TEMPLATES, (self.actor.org, row[0]))
