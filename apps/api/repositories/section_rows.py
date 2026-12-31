# 以稳定的章节代号维护当前投影、父子关系和只追加的正文版本。
# 不改写人工作品的换行、空格或字符形式，也不通过内容相同推定用户做过回退。
from dataclasses import asdict
from hashlib import sha256

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.authoring import Book, Node, Section, Snapshot
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.workflow import States
from apps.api.repositories.core import Scoped
from apps.api.repositories.section_changes import MODES, PLACEHOLDER

_BOOK = TypeAdapter(Book)
_REF = TypeAdapter(tuple[str, int])
_VERSION = TypeAdapter(tuple[int, str, str])

_UPSERT = """
insert into public.bid_sections as current (
    org_id,project_id,snapshot_id,section_ref,sort_order,title,is_mandatory,render_mode,
    mapped_scoring_ids,bound_asset_ids,human_content,ai_draft_content,placeholder_count,
    content_sha256,confirmed,version)
select %(org)s,%(project)s,%(snapshot)s,r.ref,r.position,r.title,r.mandatory,r.mode,
       r.scores,r.assets,r.human,r.draft,r.placeholders,r.digest,r.confirmed,r.version
from jsonb_to_recordset(%(rows)s) as r(ref text,position int,title text,mandatory boolean,
    mode text,scores bigint[],assets bigint[],human text,draft text,placeholders int,digest text,
    confirmed boolean,version int)
on conflict(org_id,project_id,section_ref) do update set
    (snapshot_id,sort_order,title,is_mandatory,render_mode,mapped_scoring_ids,bound_asset_ids,
     human_content,ai_draft_content,placeholder_count,content_sha256,confirmed,version,active)=
    (excluded.snapshot_id,excluded.sort_order,excluded.title,excluded.is_mandatory,
     excluded.render_mode,excluded.mapped_scoring_ids,excluded.bound_asset_ids,
     excluded.human_content,excluded.ai_draft_content,excluded.placeholder_count,
     excluded.content_sha256,excluded.confirmed,excluded.version,true)
where (current.active or current.version=0) and (
    (current.version=excluded.version and current.human_content=excluded.human_content)
    or excluded.version=current.version+1)
returning section_ref,id"""
_LINK = """
with links as (
  select item->>'id' as ref,item->>'parent' as parent from jsonb_array_elements(%(nodes)s) item
)
update public.bid_sections child set parent_id=parent.id
from links left join public.bid_sections parent
    on (parent.org_id,parent.project_id,parent.snapshot_id,parent.section_ref)=
       (%(org)s,%(project)s,%(snapshot)s,links.parent)
where (child.org_id,child.project_id,child.snapshot_id,child.section_ref)=
    (%(org)s,%(project)s,%(snapshot)s,links.ref)
    and (links.parent='' or parent.id is not null)"""
_SAVE = """
insert into public.bid_section_versions (
    org_id,project_id,section_id,snapshot_id,version,human_content,content_sha256,
    saved_by,identical_to_version)
select s.org_id,s.project_id,s.id,s.snapshot_id,s.version,s.human_content,s.content_sha256,%s,
    (select max(v.version) from public.bid_section_versions v
     where v.org_id=s.org_id and v.section_id=s.id and v.version<s.version
       and v.content_sha256=s.content_sha256 and v.human_content=s.human_content)
from public.bid_sections s
where s.org_id=%s and s.project_id=%s and s.snapshot_id=%s and s.version>0
  and not exists (select from public.bid_section_versions v
     where (v.org_id,v.section_id,v.version)=(s.org_id,s.id,s.version)
       and v.content_sha256=s.content_sha256 and v.human_content=s.human_content)"""


def _row(node: Node, section: Section, position: int, anchors: dict[str, int]) -> dict[str, object]:
    if any(ref not in anchors for ref in node.scores) or (
        node.anchor and node.anchor not in anchors
    ):
        raise BusinessError(Code.STALE)
    return {
        "ref": node.id,
        "position": position,
        "title": node.title,
        "mandatory": node.mandatory,
        "mode": MODES[node.mode],
        "scores": [anchors[ref] for ref in node.scores],
        "assets": sorted({item.id for item in node.assets}),
        "human": section.human,
        "draft": section.draft,
        "placeholders": len(PLACEHOLDER.findall(section.human)),
        "digest": sha256(section.human.encode()).hexdigest(),
        "confirmed": section.confirmed,
        "version": section.version,
    }


class SectionRows(Scoped):
    def _last_book(self, project: int) -> Book | None:
        row = self.conn.execute(
            """select details from private.section_snapshots
            where org_id=%s and project_id=%s order by revision desc,id desc limit 1""",
            (self.actor.org, project),
        ).fetchone()
        return _BOOK.validate_python(row[0]) if row else None

    def _versions(self, project: int, section: str) -> tuple[Snapshot, ...]:
        rows = self.conn.execute(
            """select v.version,v.human_content,v.content_sha256
            from public.bid_section_versions v join public.bid_sections s
            on (s.org_id,s.project_id,s.id)=(v.org_id,v.project_id,v.section_id)
            where s.org_id=%s and s.project_id=%s and s.section_ref=%s order by v.version""",
            (self.actor.org, project, section),
        )
        return tuple(Snapshot(*_VERSION.validate_python(row, strict=True)) for row in rows)

    def _book_snapshot(
        self, state: Book, states: States, match_id: int, rule: int, publish: bool
    ) -> int:
        row = self.conn.execute(
            """insert into private.section_snapshots(org_id,project_id,revision,package_ref,
            rule_version,match_snapshot_id,actor_id,details,states,job_id,published)
            values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (
                self.actor.org,
                state.project,
                state.revision,
                state.package,
                rule,
                match_id,
                self.actor.uid,
                Jsonb(asdict(state)),
                list(states),
                state.job,
                publish,
            ),
        ).fetchone()
        if not row or type(row[0]) is not int:
            raise BusinessError(Code.STALE)
        return row[0]

    def _publish_draft(self, state: Book, snapshot: int, target: str) -> dict[str, int]:
        # 起草发布只写建议区和投影所属快照，数据库写入清单中排除正文、版本和确认位。
        section = next((s for s in state.sections if s.id == target), None)
        if section is None:
            raise BusinessError(Code.STALE)
        changed = self.conn.execute(
            """update public.bid_sections set ai_draft_content=%s
            where org_id=%s and project_id=%s and section_ref=%s and active
              and render_mode='narrative' and version=%s and human_content=%s and confirmed=%s""",
            (
                section.draft,
                self.actor.org,
                state.project,
                target,
                section.version,
                section.human,
                section.confirmed,
            ),
        )
        if changed.rowcount != 1:
            raise BusinessError(Code.STALE)
        rows = self.conn.execute(
            """update public.bid_sections set snapshot_id=%s
            where org_id=%s and project_id=%s and active returning section_ref,id""",
            (snapshot, self.actor.org, state.project),
        )
        ids = dict(_REF.validate_python(row, strict=True) for row in rows)
        if set(ids) != {s.id for s in state.sections}:
            raise BusinessError(Code.STALE)
        return ids

    def _project_sections(
        self, state: Book, snapshot: int, anchors: dict[str, int]
    ) -> dict[str, int]:
        sections = {s.id: s for s in state.sections}
        rows = [_row(n, sections[n.id], i, anchors) for i, n in enumerate(state.nodes, 1)]
        args = {
            "org": self.actor.org,
            "project": state.project,
            "snapshot": snapshot,
            "rows": Jsonb(rows),
            "nodes": Jsonb([{"id": n.id, "parent": n.parent} for n in state.nodes]),
        }
        saved = self.conn.execute(_UPSERT, args)
        result = dict(_REF.validate_python(row, strict=True) for row in saved)
        if len(result) != len(rows) or self.conn.execute(_LINK, args).rowcount != len(rows):
            raise BusinessError(Code.STALE)
        self.conn.execute(
            """update public.bid_sections set active=false where org_id=%s and project_id=%s
            and active and snapshot_id<>%s""",
            (self.actor.org, state.project, snapshot),
        )
        self.conn.execute(_SAVE, (self.actor.uid, self.actor.org, state.project, snapshot))
        return result
