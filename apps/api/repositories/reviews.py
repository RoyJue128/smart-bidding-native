# 串行化本组织项目的扫描、人工处理、导出排队和发布。旧版仅供核对。
# 不生成审查意见，不调用引擎。任务完成、审计与幂等回执在服务外层事务提交。
from dataclasses import asdict, replace
from uuid import UUID

from psycopg.types.json import Jsonb

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Job, Project
from apps.api.domain.review import EXPORT, KINDS, SCAN, Report
from apps.api.domain.workflow import Stage, States, advance
from apps.api.repositories.archives import ArchiveStore
from apps.api.repositories.exports import check_formats
from apps.api.repositories.layouts import _HASH


def _eligible(report: Report) -> None:
    if {i.kind for i in report.issues} != set(KINDS):
        raise BusinessError(Code.STALE)
    waived = {w.issue for w in report.waivers}
    for issue in report.issues:
        if issue.kind == "diff" and issue.risk != "green":
            raise BusinessError(Code.STAGE)
        if issue.risk == "green":
            continue
        if (issue.risk == "red" or issue.kind == "deferred") and issue.id not in waived:
            raise BusinessError(Code.STAGE)


def _scan_result(old: Report, state: Report) -> None:
    if old.status != "processing" or state != replace(
        old, status="ready", issues=state.issues, brief=state.brief, fallback=state.fallback
    ):
        raise BusinessError(Code.STALE)
    if len(state.issues) != len({i.id for i in state.issues}) or not state.brief.strip():
        raise BusinessError(Code.BAD)
    if any(
        not i.id or i.kind not in KINDS or i.risk not in {"red", "amber", "green"}
        for i in state.issues
    ):
        raise BusinessError(Code.BAD)


class ReviewStore(ArchiveStore):
    def review(self, project: int, lock: bool = False) -> Report | None:
        """按项目号读有权访问的最新报告。可选加锁，旧扫描由调用方判过期，成品失效拒绝。"""
        self.project(project, lock)
        report = self._report(project)
        if report and report.status == "published":
            self._verify_published(report)
        return report

    def _event(self, state: Report) -> None:
        self.conn.execute(
            """insert into private.review_events(org_id,project_id,input_revision,review_id,
               job_id,actor_id,status,details) values (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                self.actor.org,
                state.project,
                state.revision,
                state.review,
                state.job,
                self.actor.uid,
                state.status,
                Jsonb(asdict(state)),
            ),
        )

    def _begin_review(self, state: Report, request: UUID) -> Report:
        empty = Report(state.project, state.revision, state.package, state.proof, state.basis)
        if not _HASH.fullmatch(state.basis) or empty != state:
            raise BusinessError(Code.STALE)
        self.conn.execute(
            """update public.projects set status='review',current_stage=6
               where org_id=%s and id=%s and revision=%s""",
            (self.actor.org, state.project, state.revision),
        )
        result = self.conn.execute(
            """update public.project_stage_states set state='in_progress'
               where org_id=%s and project_id=%s and input_revision=%s and stage_no=6
                 and state in ('not_started','needs_review','in_progress')""",
            (self.actor.org, state.project, state.revision),
        )
        if result.rowcount != 1:
            raise BusinessError(Code.STAGE)
        job = self.enqueue(state.project, state.revision, request, SCAN)
        return replace(state, review=job, job=job)

    def _begin_export(self, state: Report, old: Report, request: UUID) -> Report:
        if old.status != "ready" or not old.job or self.job(old.job).status != "succeeded":
            raise BusinessError(Code.STALE)
        if state != replace(old, status="exporting", formats=state.formats, job=None):
            raise BusinessError(Code.STALE)
        check_formats(state.formats)
        _eligible(state)
        job = self.enqueue(state.project, state.revision, request, EXPORT)
        return replace(state, job=job)

    def _claim_review(self, state: Report, kind: str) -> Job:
        if not state.job:
            raise BusinessError(Code.JOB)
        job = self.job(state.job, True)
        if job.kind != kind or job.project != state.project or not job.current:
            raise BusinessError(Code.STALE)
        if job.status != "running" or job.expired or self.job_owner(job.id) != self.actor:
            raise BusinessError(Code.JOB)
        return job

    def _step(
        self, project: Project, state: Report, states: States, request: UUID | None
    ) -> Report:
        if state.status == "published":
            expected = advance(project.states, 6, human=True, ready=True, published=True)
        else:
            expected = (*project.states[:5], Stage.ACTIVE)
        if states != expected:
            raise BusinessError(Code.STAGE)
        if state.status == "processing" and request is not None:
            return self._begin_review(state, request)
        old = self._report(project.id)
        if not old or not old.review or old.review != state.review:
            raise BusinessError(Code.STALE)
        if state.status == "exporting" and request is not None:
            return self._begin_export(state, old, request)
        if request is not None:
            raise BusinessError(Code.STALE)
        if state.status == "ready":
            _scan_result(old, state)
            self._claim_review(state, SCAN)
            return state
        if old.status != "exporting" or state != replace(
            old, status="published", files=state.files
        ):
            raise BusinessError(Code.STALE)
        _eligible(state)
        return self._publish_export(state, self._claim_review(state, EXPORT))

    def save_review(self, state: Report, states: States, request: UUID | None = None) -> Report:
        """按输入快照和阶段存储报告，排队时须请求号。返回实存版，过期、失租、冲突回滚。"""
        with self.conn.transaction():
            self._check_rules(self.rules().revision)
            project = self.project(state.project, True)
            self._verified_input(project, state)
            saved = self._step(project, state, states, request)
            self._event(saved)
            if saved.status in {"processing", "exporting"} and (
                not saved.job or not self.job(saved.job).current
            ):
                raise BusinessError(Code.STALE)
            return saved
