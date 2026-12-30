# 只追加本组织、当前扫描的人工豁免及发布决定。旧决定保留，不跨扫描复用。
# 仅查有效系统归档及已确认条款。历史上传标题由服务另行比对，不打开原件或还原清洗实体。
import re
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Project
from apps.api.domain.review import Report, Waiver
from apps.api.domain.workflow import Stage, authorize
from apps.api.repositories.layouts import LayoutStore, _proof

_REPORT = TypeAdapter(Report)
_RECORD = TypeAdapter(tuple[int, str, str, str, datetime])
_ENTITY = re.compile(
    r"(?:^|[\n；;。，,])\s*(?:项目名称|项目名|(?:甲方|采购人|招标人|业主)(?:名称)?)"
    r"\s*[:：]\s*([^\n；;。，,]+)"
)
_NAMES = """
with sources as (
    select h.project_id from public.history_bids h
    join private.project_archives a on (a.org_id,a.project_id,a.history_id,a.copy_id)=
        (h.org_id,h.project_id,h.id,h.file_id) and a.mode='submitted'
    join public.file_objects f on (h.org_id,h.file_id)=(f.org_id,f.id)
    where h.org_id=%(org)s and h.active and f.active and h.status='ready'
      and h.source_kind='system_archive' and h.sanitized_legacy_entities
      and h.project_id<>%(current)s
), projects as (
    select p.id,p.title from public.projects p where p.org_id=%(org)s and
     (p.id=%(current)s or (p.status='archived' and p.is_historical_archive
       and p.id in (select project_id from sources)))
)
select p.id=%(current)s,p.title,c.requirement_text from projects p
left join lateral (select id,selected_package from private.tender_snapshots
    where org_id=%(org)s and project_id=p.id and states[1]='confirmed' and phase='ready'
    order by revision desc,id desc limit 1) t on true
left join private.tender_members m on m.org_id=%(org)s and m.project_id=p.id and m.snapshot_id=t.id
left join public.tender_clauses c on c.org_id=m.org_id and c.project_id=p.id and c.id=m.clause_id
    and c.confirmed and c.package_ref in ('',t.selected_package) and c.table_key='metadata'
"""


def _waiver(row: tuple[object, ...]) -> Waiver:
    identifier, issue, reason, alias, at = _RECORD.validate_python(row, strict=True)
    return Waiver(identifier, issue, reason, alias, at.isoformat())


def _waivable(report: Report, issue: str, reason: str) -> None:
    if len("".join(reason.split())) < 8:
        raise BusinessError(Code.BAD)
    if report.status != "ready" or any(w.issue == issue for w in report.waivers):
        raise BusinessError(Code.STALE)
    found = next((item for item in report.issues if item.id == issue), None)
    if not found or found.kind == "diff" or found.risk not in {"red", "amber"}:
        raise BusinessError(Code.STAGE)


class DecisionStore(LayoutStore):
    def legacy_entities(self, project: int) -> tuple[str, ...]:
        """输入可见项目号，返回本组织历史核验用旧名，排除当前实体。越权拒绝。"""
        self.project(project)
        current: set[str] = set()
        previous: set[str] = set()
        rows = self.conn.execute(_NAMES, {"org": self.actor.org, "current": project})
        for selected, title, clause in rows:
            target = current if selected else previous
            target.add(str(title).strip())
            if isinstance(clause, str):
                target.update(name.strip() for name in _ENTITY.findall(clause))
        return tuple(sorted(name for name in previous - current if name and "【" not in name))

    def _report(self, project: int) -> Report | None:
        row = self.conn.execute(
            """select details from private.review_events where org_id=%s and project_id=%s
               order by id desc limit 1""",
            (self.actor.org, project),
        ).fetchone()
        if not row:
            return None
        report = _REPORT.validate_python(row[0])
        decisions = self.conn.execute(
            """select id,issue_ref,reason,actor_alias,created_at from public.review_decisions
               where org_id=%s and project_id=%s and review_id=%s and input_revision=%s
                 and decision='waive' order by id""",
            (self.actor.org, project, report.review, report.revision),
        )
        return replace(report, waivers=tuple(_waiver(d) for d in decisions))

    def _verified_input(self, project: Project, report: Report) -> None:
        authorize(project.states, 6)
        if project.revision != report.revision or project.states[5] == Stage.CONFIRMED:
            raise BusinessError(Code.STALE)
        layout = self._latest_layout(project.id)
        if not layout or layout.status != "confirmed" or layout.revision != project.revision:
            raise BusinessError(Code.STALE)
        if (
            layout.package != report.package
            or not layout.proof
            or layout.proof.digest != report.proof
        ):
            raise BusinessError(Code.STALE)
        _proof(layout)
        self._book_for_layout(layout, project)
        self._current_layout(layout)

    def _clause_ids(self, state: Report, issue_ids: set[str]) -> list[int]:
        refs = [i.anchor_id for i in state.issues if i.id in issue_ids and i.anchor_id]
        if not refs:
            return []
        rows = self.conn.execute(
            """select distinct c.id from private.section_projects s join private.tender_members m
                    on (m.org_id,m.project_id,m.snapshot_id)=
                       (s.org_id,s.project_id,s.tender_snapshot_id)
               join public.tender_clauses c
                 on (c.org_id,c.project_id,c.id)=(m.org_id,m.project_id,m.clause_id)
               where s.org_id=%s and s.project_id=%s and s.revision=%s
                 and c.clause_ref=any(%s) and c.package_ref in ('',%s) order by c.id""",
            (self.actor.org, state.project, state.revision, refs, state.package),
        )
        return [TypeAdapter(int).validate_python(row[0], strict=True) for row in rows]

    def _decision(
        self, state: Report, request: UUID, issue: str = "", reason: str = ""
    ) -> tuple[object, ...]:
        ids = [issue] if issue else [w.issue for w in state.waivers]
        path = None if issue else state.files[0].artifact.key
        row = self.conn.execute(
            """insert into public.review_decisions(org_id,project_id,input_revision,review_id,
               reviewer_id,request_id,decision,issue_ref,issue_refs,waived_clause_ids,reason,
               actor_alias,snapshot_export_path)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               returning id,issue_ref,reason,actor_alias,created_at""",
            (
                self.actor.org,
                state.project,
                state.revision,
                state.review,
                self.actor.uid,
                request,
                "waive" if issue else "publish",
                issue,
                Jsonb(ids),
                self._clause_ids(state, set(ids)),
                reason,
                self.actor.alias,
                path,
            ),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)
        return row

    def waive(
        self, project: int, revision: int, review: int, issue: str, reason: str, request: UUID
    ) -> Waiver:
        """为当前报告的单项人工处置追加记录并返回持久化时间。过期、重复或不可豁免拒绝。"""
        with self.conn.transaction():
            self._check_rules(self.rules().revision)
            current = self.project(project, True)
            report = self._report(project)
            if not report or report.review != review or report.revision != revision:
                raise BusinessError(Code.STALE)
            self._verified_input(current, report)
            _waivable(report, issue, reason)
            return _waiver(self._decision(report, request, issue, reason))
