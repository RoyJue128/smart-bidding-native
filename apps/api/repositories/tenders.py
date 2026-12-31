# 在同一事务发布招标快照、任务输入、项目卡和六阶段状态，按项目行锁串行化。
# 只检查版本、原件、包和领取归属；业务确认资格和补遗裁决由领域层负责。
import re
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Project
from apps.api.domain.tenders import Clause, Tender
from apps.api.domain.workflow import STAGES, Stage, States
from apps.api.repositories.jobs import Jobs
from apps.api.repositories.tender_rows import TenderRows

_PHASES = {
    "tender_scan": "scanning",
    "tender_package": "decomposing",
    "tender_addendum": "updating",
}
_RESULT = {
    "scanning": {"choose_package"},
    "decomposing": {"ready"},
    "updating": {"ready", "review_delta"},
}
_LIMIT = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,2})?")


def _check_clause(item: Clause, package: str, pages: dict[int, int]) -> None:
    line = item.line
    if not package or line.package not in {"", package} or item.document not in pages:
        raise BusinessError(Code.DENIED)
    if line.page is not None and not 1 <= line.page <= pages[item.document]:
        raise BusinessError(Code.STALE)
    if (line.page is None or line.bbox is None) and not line.uncertain:
        raise BusinessError(Code.BAD)
    if line.bbox:
        x0, y0, x1, y1 = line.bbox
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise BusinessError(Code.BAD)
    if item.table == "templates" and not line.template:
        raise BusinessError(Code.BAD)
    if item.fallback:
        expected = "red" if item.critical or item.star else "amber"
        if item.source != "rule" or item.confidence is not None or item.risk != expected:
            raise BusinessError(Code.BAD)


def _rows(state: Tender) -> Iterator[Clause]:
    yield from state.clauses
    for change in state.changes:
        if change.before:
            yield change.before
        if change.after:
            yield change.after


def _check_origins(state: Tender, previous: Tender | None) -> None:
    # 待核补遗的来源在差异里，明确范围后才进入当前条款。人工校正只改变展示值和确认位。
    known = {c.id: c for c in _rows(previous)} if previous else {}
    producing = (
        previous is not None
        and previous.status in {"decomposing", "updating"}
        and previous.revision == state.revision
        and previous.job is not None
    )
    for item in _rows(state):
        old = known.get(item.id)
        if old is None:
            if item.fallback and (
                not producing or item.document != state.documents[-1].id or item.confirmed
            ):
                raise BusinessError(Code.STALE)
            known[item.id] = item
        elif old.fallback or item.fallback:
            text = old.text if old.isolated else item.text
            if replace(old, text=text, confirmed=item.confirmed) != item:
                raise BusinessError(Code.STALE)


def _validate(state: Tender, previous: Tender | None) -> None:
    pages = {doc.id: doc.pages for doc in state.documents}
    if not pages or len(pages) != len(state.documents):
        raise BusinessError(Code.BAD)
    if state.documents[0].kind != "primary_tender" or any(
        doc.kind != "addendum" for doc in state.documents[1:]
    ):
        raise BusinessError(Code.STALE)
    if previous and previous.package and state.package != previous.package:
        raise BusinessError(Code.STALE)
    if previous and state.status == "review_delta" and state.clauses != previous.clauses:
        raise BusinessError(Code.STALE)
    if previous and list(pages)[: len(previous.documents)] != [d.id for d in previous.documents]:
        raise BusinessError(Code.STALE)
    if state.package and state.package not in {p.ref for p in state.packages}:
        raise BusinessError(Code.BAD)
    if len({c.id for c in state.clauses}) != len(state.clauses):
        raise BusinessError(Code.BAD)
    for clause in _rows(state):
        _check_clause(clause, state.package, pages)
    _check_origins(state, previous)


def _amount(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    if not _LIMIT.fullmatch(raw) or Decimal(raw) <= 0:
        raise BusinessError(Code.BAD)
    return Decimal(raw)


class TenderStore(TenderRows, Jobs):
    def _check_publish(self, state: Tender, previous: Tender) -> None:
        if state.status not in _RESULT.get(previous.status, set()) or not previous.job:
            raise BusinessError(Code.STALE)
        if state.job not in {previous.job, None}:
            raise BusinessError(Code.STALE)
        job = self.job(previous.job, True)
        if _PHASES.get(job.kind) != previous.status:
            raise BusinessError(Code.JOB)
        if job.status != "running" or job.expired or not job.current:
            raise BusinessError(Code.JOB)
        if self.job_owner(job.id) != self.actor or job.project != state.project:
            raise BusinessError(Code.DENIED)

    def _version(self, state: Tender, project: Project, old: Tender | None, kind: str) -> None:
        if project.status not in {"drafting", "review"}:
            raise BusinessError(Code.STALE)
        if not old:
            if len(state.documents) != 1 or state.package:
                raise BusinessError(Code.STALE)
            if kind != "tender_scan" or not (
                state.revision == project.revision + 1 or state.revision == project.revision == 1
            ):
                raise BusinessError(Code.STALE)
            return
        if old.revision != project.revision:
            raise BusinessError(Code.STALE)
        if state.revision == old.revision and not kind:
            self._check_publish(state, old)
        elif state.revision != old.revision + 1:
            raise BusinessError(Code.STALE)
        self._selection(old, state, kind)

    def _selection(self, old: Tender, state: Tender, kind: str) -> None:
        if kind == "tender_package":
            if (
                old.status != "choose_package"
                or old.package
                or state.package not in {p.ref for p in old.packages}
            ):
                raise BusinessError(Code.STALE)
        elif old.package != state.package:
            raise BusinessError(Code.STALE)
        if kind == "tender_addendum" and (not old.package or old.status != "ready"):
            raise BusinessError(Code.STALE)
        if kind == "tender_scan" or len(state.documents) != len(old.documents) + int(
            kind == "tender_addendum"
        ):
            raise BusinessError(Code.STALE)

    def _set_project(self, state: Tender, states: States, current: int) -> None:
        if len(states) != STAGES:
            raise BusinessError(Code.STAGE)
        name = next((p.name for p in state.packages if p.ref == state.package), None)
        stage = next((i for i, s in enumerate(states, 1) if s != Stage.CONFIRMED), STAGES)
        result = self.conn.execute(
            """update public.projects set revision=%s,tender_code=%s,selected_package_name=%s,
                 max_bid_limit_wan=%s,current_stage=%s
               where org_id=%s and id=%s and revision=%s""",
            (
                state.revision,
                state.tender_code,
                name,
                _amount(state.max_bid_limit_wan),
                stage,
                self.actor.org,
                state.project,
                current,
            ),
        )
        if result.rowcount != 1:
            raise BusinessError(Code.STALE)
        # 没有变化的已确认阶段沿用原确认人与时刻，重开清除现行确认，旧版保留。
        result = self.conn.execute(
            """update public.project_stage_states s set state=v.value,input_revision=%s,
               confirmed_by=case when v.value='confirmed' then coalesce(s.confirmed_by,%s) end,
               confirmed_at=case when v.value='confirmed'
                                   then coalesce(s.confirmed_at,statement_timestamp()) end
               from unnest(%s::text[]) with ordinality as v(value,n)
               where s.org_id=%s and s.project_id=%s and s.stage_no=v.n""",
            (state.revision, self.actor.uid, list(states), self.actor.org, state.project),
        )
        if result.rowcount != STAGES:
            raise BusinessError(Code.STAGE)

    def save_tender(
        self, state: Tender, states: States, request: UUID | None = None, kind: str = ""
    ) -> Tender:
        """输入已裁决快照、阶段与可选任务，返回写入快照。版本过期、错包或失效领取拒绝。"""
        if (request is None) != (kind == "") or (kind and _PHASES.get(kind) != state.status):
            raise BusinessError(Code.BAD)
        project = self.project(state.project, True)
        previous = self.tender(state.project)
        _validate(state, previous)
        self._version(state, project, previous, kind)
        self._bind_pages(state)
        self._set_project(state, states, project.revision)
        if request is not None:
            job = self.enqueue(state.project, state.revision, request, kind)
            self._bind_job(state, job)
            state = replace(state, job=job)
        self._snapshot(state, states)
        return state
