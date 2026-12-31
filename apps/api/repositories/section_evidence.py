# 解析大纲的真实条款行、确认过的本包材料及清洗历史页，保存可重放的引用。
# 只维护授权和来源一致性，不做评分、生成或批准正文。
from dataclasses import dataclass

from pydantic import TypeAdapter

from apps.api.domain.authoring import Book
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Evidence
from apps.api.repositories.matches import MatchStore

_CONTEXT = TypeAdapter(tuple[int, int, int, str])
_ANCHOR = TypeAdapter(tuple[str, int, str])
_INDEX = TypeAdapter(int)


@dataclass(frozen=True)
class Inputs:
    tender: int
    match: int
    rule: int
    basis: str


class SectionEvidence(MatchStore):
    def _inputs(self, project: int, revision: int, package: str) -> Inputs:
        row = self.conn.execute(
            """select tender_snapshot_id,match_snapshot_id,rule_version,basis
            from private.section_projects where org_id=%s and project_id=%s
              and revision=%s and package_ref=%s""",
            (self.actor.org, project, revision, package),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)
        return Inputs(*_CONTEXT.validate_python(row, strict=True))

    def _source_clauses(self, state: Book, inputs: Inputs) -> dict[str, int]:
        rows = self.conn.execute(
            """select c.clause_ref,c.id,c.table_key from private.tender_members m
            join public.tender_clauses c
              on (c.org_id,c.project_id,c.id)=(m.org_id,m.project_id,m.clause_id)
            where (m.org_id,m.project_id,m.snapshot_id)=(%s,%s,%s) and c.package_ref in ('',%s)""",
            (self.actor.org, state.project, inputs.tender, state.package),
        )
        anchors = {}
        scores = set()
        for row in rows:
            ref, identifier, table = _ANCHOR.validate_python(row, strict=True)
            anchors[ref] = identifier
            if table == "scoring":
                scores.add(ref)
        if any(set(node.scores) - scores for node in state.nodes):
            raise BusinessError(Code.STALE)
        return anchors

    def _material(self, state: Book, inputs: Inputs, ref: Evidence) -> None:
        if ref.kind != "asset":
            raise BusinessError(Code.DENIED)
        row = self.conn.execute(
            """select 1 from private.match_bindings b join private.match_candidates v
            on (v.org_id,v.project_id,v.kind,v.id,v.version)=
               (b.org_id,b.project_id,'asset',b.asset_id,b.source_version)
            where b.org_id=%s and b.project_id=%s and b.snapshot_id=%s
              and v.revision=%s and b.asset_id=%s and b.source_version=%s
              and b.usage='material'""",
            (self.actor.org, state.project, inputs.match, state.revision, ref.id, ref.revision),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)

    def _history_index(self, ref: Evidence) -> int | None:
        if ref.kind != "history":
            raise BusinessError(Code.DENIED)
        # 端口用原件版本和页码引用。同页多块时不猜测具体块号。
        rows = self.conn.execute(
            """select chunk_index from private.section_history
               where org_id=%s and id=%s and version=%s and page_no=%s
               order by chunk_index limit 2""",
            (self.actor.org, ref.id, ref.revision, ref.page),
        ).fetchall()
        if not rows:
            raise BusinessError(Code.STALE)
        return _INDEX.validate_python(rows[0][0], strict=True) if len(rows) == 1 else None

    def _check_refs(self, state: Book, inputs: Inputs) -> dict[Evidence, int | None]:
        assets = {ref for node in state.nodes for ref in node.assets}
        history = {ref for section in state.sections for ref in section.history}
        refs: dict[Evidence, int | None] = {}
        for ref in sorted(assets | history, key=lambda item: (item.kind, item.id, item.page)):
            entry = self._checked_entry(ref.kind, ref.id)
            if entry.revision != ref.revision or not 1 <= ref.page <= entry.pages:
                raise BusinessError(Code.STALE)
            if ref in assets:
                self._material(state, inputs, ref)
                refs[ref] = None
            if ref in history:
                refs[ref] = self._history_index(ref)
        return refs

    def _store_refs(
        self,
        state: Book,
        snapshot: int,
        anchors: dict[str, int],
        ids: dict[str, int],
        indexes: dict[Evidence, int | None],
    ) -> None:
        contents = {s.id: s for s in state.sections}
        rows: list[tuple[object, ...]] = []
        for node in state.nodes:
            key = (self.actor.org, state.project, snapshot, ids[node.id])
            if node.anchor:
                rows.append((*key, "anchor", anchors[node.anchor], None, None, None, None, None))
            for score in node.scores:
                rows.append((*key, "score", anchors[score], None, None, None, None, None))
            for item in node.assets:
                rows.append((*key, "material", None, item.id, None, item.revision, item.page, None))
            for item in contents[node.id].history:
                rows.append(
                    (*key, "history", None, None, item.id, item.revision, item.page, indexes[item])
                )
        if rows:
            with self.conn.cursor() as cursor:
                cursor.executemany(
                    """insert into private.section_bindings(
                  org_id,project_id,snapshot_id,section_id,
                  purpose,clause_id,asset_id,history_id,source_version,page_no,chunk_index)
                  values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    rows,
                )
