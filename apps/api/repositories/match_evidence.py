# 落库前复核组织、资料版本、页码和条款归属。过期证书等只作拒绝依据。
# 不从候选推断已采用证据，不根据建议自动产生任何人工决定。
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry
from apps.api.domain.matches import Decision, Evidence, Finding, Matching, Material
from apps.api.repositories.core import Scoped
from apps.api.repositories.history import ENTRY, _select

_ANCHOR = TypeAdapter(tuple[str, int])
_AUTHOR = TypeAdapter(tuple[UUID, datetime])


@dataclass(frozen=True)
class Binding:
    usage: str
    finding: str
    source: Evidence
    material: Material | None = None


def _bindings(state: Matching) -> Iterator[Binding]:
    for material in state.materials:
        yield Binding(
            "material", "", Evidence("asset", material.id, material.revision, 0), material
        )
    for item in state.findings:
        for ref in item.evidence:
            yield Binding("evidence", item.id, ref)
        for ref in item.candidates:
            yield Binding("candidate", item.id, ref)
    for choice in state.decisions:
        if choice.action == "referenced_history" and (
            not choice.source or choice.source.kind != "history"
        ):
            raise BusinessError(Code.BAD)
        if choice.source:
            yield Binding("decision", choice.finding, choice.source)


def _supplement(item: Material | None) -> tuple[date | None, Decimal | None, str | None]:
    if not item:
        return None, None, None
    if item.voltage_kv and not (item.voltage_kv.isascii() and item.voltage_kv.isdecimal()):
        raise BusinessError(Code.BAD)
    try:
        signed = date.fromisoformat(item.signed_date) if item.signed_date else None
    except ValueError:
        raise BusinessError(Code.BAD) from None
    return signed, Decimal(item.voltage_kv) if item.voltage_kv else None, item.scope or None


class MatchEvidence(Scoped):
    def _checked_entry(self, kind: str, identifier: int) -> Entry:
        query = (
            _select(kind)
            + """and t.id=%s and exists (
            select from private.match_sources v where
            (v.org_id,v.kind,v.id,v.version)=(t.org_id,%s,t.id,t.version))
            for share of t,f"""
        )
        row = self.conn.execute(query, (self.actor.org, identifier, kind)).fetchone()
        if not row:
            raise BusinessError(Code.STALE)
        item = ENTRY.validate_python(row[0])
        if item.status != "ready" or (kind == "history" and not item.sanitized):
            raise BusinessError(Code.STALE)
        return item

    def _binding_row(
        self, state: Matching, snapshot: int, binding: Binding, item: Entry
    ) -> tuple[object, ...]:
        ref = binding.source
        if item.revision != ref.revision or (
            not binding.material and not 1 <= ref.page <= item.pages
        ):
            raise BusinessError(Code.STALE)
        if item.kind == "history" and not any(block.page == ref.page for block in item.blocks):
            raise BusinessError(Code.STALE)
        if binding.usage == "candidate":
            eligible = self.conn.execute(
                """select 1 from private.match_candidates where
                (org_id,project_id,revision,kind,id,version)=(%s,%s,%s,%s,%s,%s)""",
                (self.actor.org, state.project, state.revision, ref.kind, ref.id, ref.revision),
            ).fetchone()
            if not eligible:
                raise BusinessError(Code.STALE)
        purpose = binding.material.purpose if binding.material else ""
        if purpose == "contract" and item.category != "contract":
            raise BusinessError(Code.BAD)
        return (
            self.actor.org,
            state.project,
            snapshot,
            ref.id if ref.kind == "asset" else None,
            ref.id if ref.kind == "history" else None,
            ref.revision,
            ref.page or None,
            binding.usage,
            binding.finding,
            purpose,
            *_supplement(binding.material),
        )

    def _store_bindings(self, state: Matching, snapshot: int) -> None:
        bindings = list(_bindings(state))
        if not bindings:
            return
        # 以固定顺序锁当前条目与原件，防止检查之后、提交之前被替换或撤销。
        keys = sorted({(b.source.kind, b.source.id) for b in bindings})
        entries = {key: self._checked_entry(*key) for key in keys}
        rows = [
            self._binding_row(state, snapshot, b, entries[b.source.kind, b.source.id])
            for b in bindings
        ]
        with self.conn.cursor() as cursor:
            cursor.executemany(
                """insert into private.match_bindings(org_id,project_id,snapshot_id,asset_id,
                history_id,source_version,page_no,usage,finding_ref,purpose,signed_date,voltage_kv,scope)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                rows,
            )

    def _anchors(self, state: Matching, tender_id: int) -> dict[str, int]:
        rows = self.conn.execute(
            """select c.clause_ref,c.id from private.tender_members m join public.tender_clauses c
            on (c.org_id,c.project_id,c.id)=(m.org_id,m.project_id,m.clause_id)
            where (m.org_id,m.project_id,m.snapshot_id)=(%s,%s,%s) and c.package_ref in ('',%s)""",
            (self.actor.org, state.project, tender_id, state.package),
        )
        return dict(_ANCHOR.validate_python(row, strict=True) for row in rows)

    def _author(
        self, state: Matching, snapshot: int, choice: Decision
    ) -> tuple[UUID, datetime | None]:
        # 版本滚动沿用同一条人工决定时，保留上一版的确认人和时间。
        row = self.conn.execute(
            """with prior as (
            select id,details from private.match_snapshots
            where org_id=%s and project_id=%s and id<%s order by revision desc,id desc limit 1)
            select c.confirmed_by,c.confirmed_at from prior p join public.clause_matches c
            on c.snapshot_id=p.id where c.org_id=%s and c.finding_ref=%s and
            (p.details->'decisions') @> %s""",
            (
                self.actor.org,
                state.project,
                snapshot,
                self.actor.org,
                choice.finding,
                Jsonb([asdict(choice)]),
            ),
        ).fetchone()
        return _AUTHOR.validate_python(row, strict=True) if row else (self.actor.uid, None)

    def _finding_row(
        self,
        state: Matching,
        snapshot: int,
        item: Finding,
        anchor: int | None,
        choice: Decision | None,
    ) -> tuple[object, ...]:
        if item.anchor_id and not anchor:
            raise BusinessError(Code.STALE)
        author, at = self._author(state, snapshot, choice) if choice else (None, None)
        assets = sorted({ref.id for ref in item.evidence if ref.kind == "asset"})
        return (
            self.actor.org,
            state.project,
            snapshot,
            state.revision,
            anchor,
            item.id,
            item.group,
            assets,
            item.risk,
            item.rule,
            state.rule_version,
            Jsonb(asdict(item)),
            choice.action if choice else None,
            choice.reason if choice else None,
            author,
            author,
            at,
        )

    def _store_evidence(self, state: Matching, snapshot: int, tender_id: int) -> None:
        self._store_bindings(state, snapshot)
        anchors = self._anchors(state, tender_id)
        choices = {d.finding: d for d in state.decisions}
        if len(choices) != len(state.decisions) or choices.keys() - {
            item.id for item in state.findings
        }:
            raise BusinessError(Code.BAD)
        rows = [
            self._finding_row(
                state, snapshot, item, anchors.get(item.anchor_id), choices.get(item.id)
            )
            for item in state.findings
        ]
        if rows:
            with self.conn.cursor() as cursor:
                cursor.executemany(
                    """insert into public.clause_matches(org_id,project_id,snapshot_id,revision,
                    clause_id,finding_ref,section_group,matched_asset_ids,risk_level,decision_source,
                    rule_code,rule_version,reasoning_chain,human_action,human_reason,confirmed_by,
                    confirmed_at) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,'rule',%s,%s,%s,%s,%s,%s,
                    case when %s::uuid is not null
                         then coalesce(%s::timestamptz,statement_timestamp()) end)""",
                    rows,
                )
