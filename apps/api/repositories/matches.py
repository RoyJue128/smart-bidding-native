# 项目行锁保护当前标包、阶段一与报价版本，紧邻旧版追加快照。
# 阶段二风险和计分只接收领域计算，不在仓储中替用户确认。
import re
from dataclasses import replace
from uuid import UUID

from pydantic import TypeAdapter

from apps.api.clients.embeddings import MODEL_ID
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Hit, Vector
from apps.api.domain.matches import Matching
from apps.api.domain.workflow import STAGES, Stage, States
from apps.api.repositories.match_evidence import MatchEvidence
from apps.api.repositories.pricing import Pricing, amounts
from apps.api.repositories.rules import RuleStore
from apps.api.repositories.tenders import TenderStore
from apps.api.repositories.vectors import MAX_HITS, RANK, ROW, Vectors, _vector

_ID = TypeAdapter(int)
_SEARCH = (
    """
with candidates as materialized (
    select e.source_type,e.source_id,e.source_version,e.chunk_index,e.content_excerpt,e.embedding
    from public.knowledge_embeddings e join private.match_candidates s
      on (s.org_id,s.kind,s.id,s.version)=(e.org_id,e.source_type,e.source_id,e.source_version)
    where e.org_id=%(org)s and e.model_id=%(model)s
       and s.project_id=%(project)s and s.revision=%(revision)s
       and (%(kind)s='all' or e.source_type=%(kind)s)
       and (e.source_type<>'history' or exists (
            select from private.section_history h where
            (h.org_id,h.id,h.version,h.chunk_index)=(e.org_id,e.source_id,e.source_version,e.chunk_index)))
"""
    + RANK
)


class MatchStore(TenderStore, RuleStore, Vectors, Pricing, MatchEvidence):
    def matchable_projects(self) -> list[int]:
        """按当前组织返回可重算的项目号，含尚无匹配结果者。异常中止规则事务。"""
        rows = self.conn.execute(
            """select project_id from private.matchable_projects
            where org_id=%s order by project_id""",
            (self.actor.org,),
        )
        return [_ID.validate_python(row[0], strict=True) for row in rows]

    def _context(self, project: int, revision: int, package: str | None = None) -> int:
        row = self.conn.execute(
            """select tender_snapshot_id,package_ref from private.matchable_projects
            where org_id=%s and project_id=%s and revision=%s""",
            (self.actor.org, project, revision),
        ).fetchone()
        if not row or type(row[0]) is not int or (package is not None and package != row[1]):
            raise BusinessError(Code.STALE)
        return row[0]

    def match_search(
        self, project: int, revision: int, kind: str, keyword: str, vector: Vector, limit: int
    ) -> list[Hit]:
        """按已授权项目版本及截止日取有效命中。组织、快照或输入不符拒绝。"""
        if (
            kind not in {"asset", "history", "all"}
            or not keyword.strip()
            or not 1 <= limit <= MAX_HITS
        ):
            raise BusinessError(Code.BAD)
        self.project(project)
        self._context(project, revision)
        self.prune_certificates()
        rows = self.conn.execute(
            _SEARCH,
            {
                "org": self.actor.org,
                "project": project,
                "revision": revision,
                "model": MODEL_ID,
                "kind": kind,
                "keyword": keyword,
                "vector": _vector(vector),
                "limit": limit,
            },
        )
        return [Hit(*ROW.validate_python(row, strict=True)) for row in rows]

    def matching(self, project: int, lock: bool = False) -> Matching | None:
        """取本组织指定项目最新匹配快照，可加项目锁。无旧版返回空，不可见拒绝。"""
        self.project(project, lock)
        return self._previous_match(project)

    def _match_publish(self, state: Matching, states: States, current: States) -> None:
        previous = self._previous_match(state.project)
        if not previous or previous.status != "processing" or state.status != "ready":
            raise BusinessError(Code.STALE)
        if not state.job or states != current:
            raise BusinessError(Code.STALE)
        # 每条建议及其回退标记属于本次核算结果，不能夹带新输入或人工决定。
        if state != replace(previous, status="ready", findings=state.findings):
            raise BusinessError(Code.STALE)
        job = self.job(state.job, True)
        if job.kind != "match_recalculate" or job.project != state.project:
            raise BusinessError(Code.JOB)
        if (
            job.status != "running"
            or job.expired
            or not job.current
            or self.job_owner(job.id) != self.actor
        ):
            raise BusinessError(Code.JOB)

    def _advance_match(self, state: Matching, states: States, request: UUID | None) -> Matching:
        tender = self.tender(state.project)
        if not tender or state.revision != tender.revision + 1:
            raise BusinessError(Code.STALE)
        if any(f.advice or f.fallback for f in state.findings):
            self._check_advice(state)
        self.save_tender(replace(tender, revision=state.revision), states)
        if state.status != "processing":
            return replace(state, job=None)
        if request is None:
            raise BusinessError(Code.BAD)
        job = self.enqueue(state.project, state.revision, request, "match_recalculate")
        return replace(state, job=job)

    def _check_advice(self, state: Matching) -> None:
        # 新建议只由同版任务发布。人工处置和确认可延续未变化的整组依据、建议及来源。
        old = self._previous_match(state.project)
        if not old or old.status == "processing" or state.status == "processing":
            raise BusinessError(Code.STALE)
        if state != replace(
            old, revision=old.revision + 1, status=state.status, job=None, decisions=state.decisions
        ):
            raise BusinessError(Code.STALE)

    def _check_rules(self, version: int) -> None:
        # 规则保存先拿组织锁再锁项目。若反序竞争则立即要求重试，不等锁成环。
        locked = self.conn.execute(
            "select pg_try_advisory_xact_lock_shared(%s)", (self.actor.org,)
        ).fetchone()
        if not locked or not locked[0] or self.rules().revision != version:
            raise BusinessError(Code.STALE)

    def save_matching(
        self, state: Matching, states: States, request: UUID | None = None
    ) -> Matching:
        """按领域快照及阶段写入，返回带任务号的实际版本。任何冲突回滚本次写入。"""
        if state.status not in {"processing", "ready", "confirmed"} or not re.fullmatch(
            "[0-9a-f]{64}", state.basis
        ):
            raise BusinessError(Code.BAD)
        if len(states) != STAGES or states[0] != Stage.CONFIRMED or states[-1] == Stage.CONFIRMED:
            raise BusinessError(Code.STAGE)
        values = amounts(state.offer)
        with self.conn.transaction():
            self._check_rules(state.rule_version)
            project = self.project(state.project, True)
            tender_id = self._context(state.project, project.revision, state.package)
            publish = state.revision == project.revision
            if publish:
                self._match_publish(state, states, project.states)
            else:
                state = self._advance_match(state, states, request)
                tender_id = self._context(state.project, state.revision, state.package)
            snapshot = self._store_match(state, tender_id, values)
            if not publish:
                self._store_prices(state, snapshot, values)
            self._store_evidence(state, snapshot, tender_id)
        return state
