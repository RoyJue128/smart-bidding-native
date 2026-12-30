# 在组织、项目、上游书稿与任务锁保护下保存排版检查点和复验证明。
# 只存私有文件绑定及结构化证据，不做转换或替代人工确认。审计由服务同事务追加。
import re
from dataclasses import asdict, replace
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.authoring import Book
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import LAYOUT_JOB, Artifact, Layout
from apps.api.domain.records import Project
from apps.api.domain.workflow import Stage, States, advance, authorize, check_object
from apps.api.repositories.sections import SectionStore

_LAYOUT = TypeAdapter(Layout)
_HASH = re.compile("[a-f0-9]{64}")


def _difference(state: Layout) -> int | None:
    if not state.proof:
        return None
    return sum(c.added + c.deleted for c in state.proof.comparisons)


def _proof(state: Layout) -> None:
    proof = state.proof
    if not proof or not _HASH.fullmatch(proof.digest):
        raise BusinessError(Code.STALE)
    if state.status == "blocked":
        return
    if not proof.actual_font or proof.failures or not proof.comparisons or _difference(state) != 0:
        raise BusinessError(Code.STALE)
    if not state.pages or any(i != p.number for i, p in enumerate(state.pages, 1)):
        raise BusinessError(Code.STALE)
    if any(c.before != c.after or not _HASH.fullmatch(c.before) for c in proof.comparisons):
        raise BusinessError(Code.STALE)


def _publication(old: Layout, state: Layout) -> tuple[str, Artifact]:
    if old.status == "processing" and state.status == "rendering" and state.docx:
        if state == replace(old, status="rendering", docx=state.docx):
            return "docx", state.docx
    if old.status == "rendering" and state.status in {"ready", "blocked"} and state.pdf:
        expected = replace(
            old, status=state.status, pdf=state.pdf, pages=state.pages, proof=state.proof
        )
        if expected == state:
            _proof(state)
            return "pdf", state.pdf
    raise BusinessError(Code.STALE)


def _new_task(state: Layout, project: Project, states: States) -> None:
    empty = Layout(state.project, state.revision, state.package, state.basis, state.config)
    if state != empty or not _HASH.fullmatch(state.basis):
        raise BusinessError(Code.STALE)
    if states[:5] != (*project.states[:4], Stage.ACTIVE):
        raise BusinessError(Code.STAGE)
    if states[5] not in {project.states[5], Stage.REVIEW}:
        raise BusinessError(Code.STAGE)


class LayoutStore(SectionStore):
    def _latest_layout(self, project: int) -> Layout | None:
        row = self.conn.execute(
            """select details from public.layout_configs where org_id=%s and project_id=%s
               order by input_revision desc limit 1""",
            (self.actor.org, project),
        ).fetchone()
        return _LAYOUT.validate_python(row[0]) if row else None

    def _current_layout(self, state: Layout) -> None:
        row = self.conn.execute(
            """select 1 from private.current_layouts
               where org_id=%s and project_id=%s and input_revision=%s and job_id=%s""",
            (self.actor.org, state.project, state.revision, state.job),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)

    def layout(self, project: int, lock: bool = False) -> Layout | None:
        """输入项目与锁选项，返回最新快照供服务核对修订或空。失效同版或越权拒绝。"""
        current = self.project(project, lock)
        state = self._latest_layout(project)
        if state and state.revision == current.revision:
            self._current_layout(state)
        return state

    def _book_for_layout(self, state: Layout, project: Project) -> Book:
        authorize(project.states, 5)
        book = self._last_book(project.id)
        if not book or book.revision != project.revision or book.package != state.package:
            raise BusinessError(Code.STALE)
        if project.status not in {"drafting", "review"} or project.states[-1] == Stage.CONFIRMED:
            raise BusinessError(Code.STAGE)
        if not book.sections or not all(s.confirmed for s in book.sections):
            raise BusinessError(Code.STAGE)
        inputs = self._inputs(project.id, project.revision, state.package)
        self._check_refs(book, inputs)
        return book

    def _bind(self, state: Layout, kind: str, artifact: Artifact) -> None:
        check_object(self.actor, self.actor.org, artifact.key)
        if not _HASH.fullmatch(artifact.digest) or not 1 <= artifact.size <= 52428800:
            raise BusinessError(Code.BAD)
        self.conn.execute(
            """with f as (
                insert into public.file_objects(org_id,project_id,revision,object_key)
                values (%s,%s,%s,%s) returning *
            )
            insert into private.layout_artifacts(org_id,project_id,job_id,render_revision,
                file_id,object_key,format,sha256,byte_count)
            select org_id,project_id,%s,revision,id,object_key,%s,%s,%s from f""",
            (
                self.actor.org,
                state.project,
                state.revision,
                artifact.key,
                state.job,
                kind,
                artifact.digest,
                artifact.size,
            ),
        )

    def _publish_layout(self, state: Layout, states: States, project: Project) -> None:
        old = self._latest_layout(state.project)
        if not old or not state.job or project.states != states or states[4] != Stage.ACTIVE:
            raise BusinessError(Code.STALE)
        kind, artifact = _publication(old, state)
        job = self.job(state.job, True)
        if job.kind != LAYOUT_JOB or not job.current or job.project != project.id:
            raise BusinessError(Code.STALE)
        if job.status != "running" or job.expired or self.job_owner(job.id) != self.actor:
            raise BusinessError(Code.JOB)
        self._bind(state, kind, artifact)
        # 文件登记也可能等待。更新时再次用实际时钟核对领取版本和有效租期。
        result = self.conn.execute(
            """update public.layout_configs c set status=%s,details=%s,last_diff_chars=%s,
                last_diff_verified_at=case when %s then clock_timestamp() end
            from public.async_jobs j
            where (c.org_id,c.project_id,c.input_revision,c.status)=(%s,%s,%s,%s)
              and (j.org_id,j.id,j.revision)=(c.org_id,c.job_id,%s)
              and j.status='running' and j.actor_id=(select auth.uid())
              and private.layout_current(j) and j.lease_until>clock_timestamp()""",
            (
                state.status,
                Jsonb(asdict(state)),
                _difference(state),
                state.proof is not None,
                self.actor.org,
                project.id,
                project.revision,
                old.status,
                job.revision,
            ),
        )
        if result.rowcount != 1:
            raise BusinessError(Code.JOB)

    def _insert_layout(self, state: Layout) -> None:
        result = self.conn.execute(
            """insert into public.layout_configs(org_id,project_id,input_revision,snapshot_id,
                job_id,render_revision,actor_id,page_settings,details,status,
                last_diff_chars,last_diff_verified_at)
            select i.org_id,i.project_id,i.revision,i.snapshot_id,j.id,j.input_revision,%s,%s,%s,%s,
                %s,case when %s then clock_timestamp() end
            from private.layout_inputs i join public.async_jobs j
              on (j.org_id,j.project_id,j.id)=(i.org_id,i.project_id,%s)
            where (i.org_id,i.project_id,i.revision,i.package_ref)=(%s,%s,%s,%s)
              and j.job_type='layout_render'""",
            (
                self.actor.uid,
                Jsonb(asdict(state.config)),
                Jsonb(asdict(state)),
                state.status,
                _difference(state),
                state.proof is not None,
                state.job,
                self.actor.org,
                state.project,
                state.revision,
                state.package,
            ),
        )
        if result.rowcount != 1:
            raise BusinessError(Code.STALE)

    def _confirm_layout(self, state: Layout, project: Project, states: States) -> None:
        old = self._latest_layout(project.id)
        if not old or old.status != "ready" or old.revision != project.revision or not old.job:
            raise BusinessError(Code.STALE)
        if replace(old, status="confirmed", revision=state.revision) != state:
            raise BusinessError(Code.STALE)
        if advance(project.states, 5, human=True, ready=True) != states:
            raise BusinessError(Code.STAGE)
        self._current_layout(old)
        if self.job(old.job, True).status != "succeeded":
            raise BusinessError(Code.JOB)
        _proof(state)

    def _advance_layout(
        self, state: Layout, project: Project, book: Book, states: States, request: UUID | None
    ) -> Layout:
        if state.revision != project.revision + 1:
            raise BusinessError(Code.STALE)
        if request is None:
            self._confirm_layout(state, project, states)
        else:
            _new_task(state, project, states)
            if project.states[4] == Stage.CONFIRMED and states[5] != Stage.REVIEW:
                old = self._latest_layout(project.id)
                if not old or (old.config, old.basis) != (state.config, state.basis):
                    raise BusinessError(Code.STAGE)
        copy = replace(book, revision=state.revision, task="", target="", job=None)
        if self.save_authoring(copy, states) != copy:
            raise BusinessError(Code.STALE)
        if request is not None:
            job = self.enqueue(project.id, state.revision, request, LAYOUT_JOB)
            state = replace(state, job=job)
        self._insert_layout(state)
        return state

    def save_layout(self, state: Layout, states: States, request: UUID | None = None) -> Layout:
        """保存排版快照和阶段，入队回填任务号。越权、冲突、失效或失租整笔拒绝。"""
        with self.conn.transaction():
            self._check_rules(self.rules().revision)
            project = self.project(state.project, True)
            book = self._book_for_layout(state, project)
            if state.revision == project.revision and request is None:
                self._publish_layout(state, states, project)
            else:
                state = self._advance_layout(state, project, book, states, request)
            self._current_layout(state)
        return state
