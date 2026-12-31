# 在项目锁内原子推进大纲、正文、招标与匹配版本。旧版保留给人工核验。
# 不做文案编写、覆盖决定或阶段审批，任务最终转移和审计由服务在同一事务提交。
from dataclasses import replace
from uuid import UUID

from apps.api.domain.authoring import Book, Snapshot
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Project
from apps.api.domain.workflow import STAGES, Stage, States
from apps.api.repositories.section_changes import (
    DRAFT,
    validate_book,
    validate_publish,
    validate_task,
)
from apps.api.repositories.section_evidence import Inputs, SectionEvidence
from apps.api.repositories.section_rows import SectionRows


def _check_stage(project: Project, state: Book, states: States) -> None:
    if project.status not in {"review", "drafting"} or project.states[-1] == Stage.CONFIRMED:
        raise BusinessError(Code.STALE)
    if len(states) != STAGES or states[:2] != (Stage.CONFIRMED, Stage.CONFIRMED):
        raise BusinessError(Code.STAGE)
    if (
        states[:2] != project.states[:2]
        or states[-1] == Stage.CONFIRMED
        or states[2] == Stage.LOCKED
    ):
        raise BusinessError(Code.STAGE)
    if state.task == DRAFT and (
        project.states[2] != Stage.CONFIRMED or states[2] != Stage.CONFIRMED
    ):
        raise BusinessError(Code.STAGE)
    if states[3] == Stage.CONFIRMED and (
        not state.sections or not all(s.confirmed for s in state.sections)
    ):
        raise BusinessError(Code.STAGE)


class SectionStore(SectionRows, SectionEvidence):
    def authoring(self, project: int, lock: bool = False) -> Book | None:
        """按项目和是否加锁取本组织最新编辑快照。无则返回空，不可见抛 DENIED。"""
        self.project(project, lock)
        return self._last_book(project)

    def section_versions(self, project: int, section: str) -> tuple[Snapshot, ...]:
        """按项目与稳定章节号读取正文历史，含已移除章，按版本升序。跨组织拒绝。"""
        self.project(project)
        return self._versions(project, section)

    def _advance_book(
        self, state: Book, prior: Book | None, states: States, request: UUID | None
    ) -> Book:
        if request is None:
            state = replace(state, task="", target="", job=None)
        else:
            validate_task(state, prior)
        previous = self._previous_match(state.project)
        if (
            not previous
            or previous.status != "confirmed"
            or previous.revision + 1 != state.revision
        ):
            raise BusinessError(Code.STALE)
        if prior and prior.revision == previous.revision and prior.basis != state.basis:
            raise BusinessError(Code.STALE)
        # 只延续本事务在锁内取得的已确认版。调用方不可提供替代的报价、规则或原件。
        matching = replace(previous, revision=state.revision, job=None)
        if self.save_matching(matching, states) != matching:
            raise BusinessError(Code.STALE)
        if request is not None:
            job = self.enqueue(state.project, state.revision, request, state.task)
            return replace(state, job=job)
        return state

    def _publish_book(self, state: Book, prior: Book | None, request: UUID | None) -> None:
        if not state.job or not prior or request is not None:
            raise BusinessError(Code.STALE)
        validate_publish(prior, state)
        job = self.job(state.job, True)
        if (
            job.kind != prior.task
            or job.project != state.project
            or self.job_owner(job.id) != self.actor
        ):
            raise BusinessError(Code.JOB)
        if not job.current:
            raise BusinessError(Code.STALE)
        if job.status != "running" or job.expired:
            raise BusinessError(Code.JOB)

    def _save_projection(
        self, state: Book, states: States, inputs: Inputs, publish: bool, draft_target: str
    ) -> None:
        anchors = self._source_clauses(state, inputs)
        references = self._check_refs(state, inputs)
        snapshot = self._book_snapshot(state, states, inputs.match, inputs.rule, publish)
        ids = (
            self._publish_draft(state, snapshot, draft_target)
            if draft_target
            else self._project_sections(state, snapshot, anchors)
        )
        self._store_refs(state, snapshot, anchors, ids, references)

    def save_authoring(self, state: Book, states: States, request: UUID | None = None) -> Book:
        """保存输入书稿、阶段及可选任务并返回实际版本。旧输入、越权、失租均回滚写入。"""
        with self.conn.transaction():
            self._check_rules(self.rules().revision)
            project = self.project(state.project, True)
            if state.revision not in {project.revision, project.revision + 1}:
                raise BusinessError(Code.STALE)
            _check_stage(project, state, states)
            prior = self._last_book(state.project)
            validate_book(state, prior)
            inputs = self._inputs(state.project, project.revision, state.package)
            publish = state.revision == project.revision
            if publish:
                if states != project.states:
                    raise BusinessError(Code.STALE)
                self._publish_book(state, prior, request)
            else:
                state = self._advance_book(state, prior, states, request)
                renewed = self._inputs(state.project, state.revision, state.package)
                if (renewed.rule, renewed.basis) != (inputs.rule, inputs.basis):
                    raise BusinessError(Code.STALE)
                inputs = renewed
            target = prior.target if publish and prior and prior.task == DRAFT else ""
            self._save_projection(state, states, inputs, publish, target)
        return state
