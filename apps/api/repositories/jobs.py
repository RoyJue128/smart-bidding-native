# 持久化任务和租约。对外只读取进度和状态，检查点保留在数据库。
# 业务重试规则与最终发布由编排层决定。
from uuid import UUID

from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Job
from apps.api.domain.workflow import Actor
from apps.api.repositories.core import Scoped

LEASE_SECONDS = 60
OWNER_ROW = TypeAdapter(tuple[UUID, int, str])

JOB_ROW = TypeAdapter(tuple[int, int | None, int, str, str, int, str, bool, bool])
_COLUMNS = """
  select j.id,j.project_id,j.revision,j.job_type,j.status,j.progress_pct,j.current_step,
         (j.status='running' and
          (j.lease_until is null or j.lease_until <= clock_timestamp())),
         private.input_current(j) and private.tender_current(j)
         and private.match_current(j) and private.authoring_current(j)
         and private.layout_current(j) and private.review_current(j)
  from public.async_jobs j where j.org_id=%s """


class Jobs(Scoped):
    def job_owner(self, identifier: int) -> Actor:
        """按任务代号取本组织有效发起人。任务缺失、跨组织、任一侧停用均抛 DENIED。"""
        row = self.conn.execute(
            """select p.id,p.org_id,p.display_name_alias
               from public.async_jobs j join public.user_profiles p
                 on (j.org_id,j.actor_id)=(p.org_id,p.id)
               where j.org_id=%s and j.id=%s and private.active_colleague(p.id)""",
            (self.actor.org, identifier),
        ).fetchone()
        if not row:
            raise BusinessError(Code.DENIED)
        return Actor(*OWNER_ROW.validate_python(row, strict=True))

    def enqueue(self, project: int, revision: int, request: UUID, kind: str) -> int:
        """按项目和请求代号入队并返回任务代号。归属错误或重复键中止事务。"""
        row = self.conn.execute(
            """insert into public.async_jobs
               (org_id,actor_id,project_id,input_revision,request_id,job_type)
               select p.org_id,%s,p.id,p.revision,%s,%s from public.projects p
               where p.org_id=%s and p.id=%s and p.revision=%s returning id""",
            (self.actor.uid, request, kind, self.actor.org, project, revision),
        ).fetchone()
        if not row:
            raise BusinessError(Code.DENIED)
        if type(row[0]) is not int:
            raise BusinessError(Code.OFFLINE)
        return row[0]

    def _lock_job(self, identifier: int) -> None:
        # SELECT 的投影可能早于锁等待执行。先只拿行锁，下一条语句再取状态和数据库时钟。
        row = self.conn.execute(
            "select id from public.async_jobs where org_id=%s and id=%s for update",
            (self.actor.org, identifier),
        ).fetchone()
        if not row:
            raise BusinessError(Code.DENIED)

    def job(self, identifier: int, lock: bool = False) -> Job:
        """按代号读取任务，修改时加行锁。无权查看时抛 DENIED。"""
        if lock:
            self._lock_job(identifier)
        query = _COLUMNS + "and j.id=%s"
        row = self.conn.execute(query, (self.actor.org, identifier)).fetchone()
        if not row:
            raise BusinessError(Code.DENIED)
        return Job(*JOB_ROW.validate_python(row, strict=True))

    def jobs(self) -> list[Job]:
        """返回本组织任务，近期变更优先。数据库异常由事务层转换。"""
        rows = self.conn.execute(
            _COLUMNS + "order by j.updated_at desc,j.id desc", (self.actor.org,)
        )
        return [Job(*JOB_ROW.validate_python(row, strict=True)) for row in rows]

    def renew_library_job(self, identifier: int, revision: int) -> None:
        """输入任务号和领取版本，锁后以实际时钟续租。非本人或失效的任务拒绝续租。"""
        self._renew(identifier, revision, "library")

    def renew_tender_job(self, identifier: int, revision: int) -> None:
        """按招标任务与领取版本续租，成功无返回，跨组织、过期或旧输入拒绝。"""
        self._renew(identifier, revision, "tender")

    def renew_match_job(self, identifier: int, revision: int) -> None:
        """按任务号与领取版本续租 60 秒，不改版本。非当前项目、规则或领取人拒绝。"""
        self._renew(identifier, revision, "match")

    def renew_authoring_job(self, identifier: int, revision: int) -> None:
        """按任务号和领取版本为本人有效任务续租，无返回。旧输入、过期或越权拒绝。"""
        self._renew(identifier, revision, "authoring")

    def renew_layout_job(self, identifier: int, revision: int) -> None:
        """按任务和领取版本为原排版人续租。失效、过期或越权抛 JOB。"""
        self._renew(identifier, revision, "layout")

    def renew_review_job(self, identifier: int, revision: int) -> None:
        """输入终审任务及领取版，成功续租无返回，越权、过期或已换版抛 JOB。"""
        self._renew(identifier, revision, "review")

    def _renew(self, identifier: int, revision: int, family: str) -> None:
        self._lock_job(identifier)
        result = self.conn.execute(
            """with instant as materialized (select clock_timestamp() as ts)
               update public.async_jobs j
               set lease_until=instant.ts+make_interval(secs=>%s),updated_at=instant.ts
               from instant
               where j.org_id=%s and j.id=%s and j.actor_id=(select auth.uid())
                 and j.revision=%s and j.status='running' and j.lease_until>instant.ts
                 and case %s::text when 'match' then j.job_type='match_recalculate'
                   when 'review' then j.job_type in ('review_scan','final_export')
                   when 'layout' then j.job_type='layout_render'
                   when 'authoring' then j.job_type in ('outline_plan','chapter_draft')
                   when 'tender' then j.job_type in
                     ('tender_scan','tender_package','tender_addendum')
                   else j.asset_id is not null or j.history_id is not null end
                 and private.input_current(j) and private.tender_current(j)
                 and private.match_current(j) and private.authoring_current(j)
                 and private.layout_current(j) and private.review_current(j)""",
            (LEASE_SECONDS, self.actor.org, identifier, revision, family),
        )
        if result.rowcount != 1:
            raise BusinessError(Code.JOB)

    def transition(self, job: Job, status: str, step: str, progress: int) -> None:
        """输入领取快照、状态、步骤和进度，无返回。迟到结果或版本冲突中止整个事务。"""
        self._lock_job(job.id)
        row = self.conn.execute(
            """update public.async_jobs j set status=%(next)s,current_step=%(step)s,
               progress_pct=%(progress)s,revision=j.revision+1,updated_at=clock_timestamp(),
               checkpoint_json=jsonb_build_object(
                    'cursor',%(progress)s::int,'version',j.input_revision),
               lease_until=case when %(next)s='running' then
                    clock_timestamp()+make_interval(secs=>%(duration)s) end
               where j.org_id=%(org)s and j.id=%(id)s and j.revision=%(revision)s
                 and j.status=%(prior)s
                 and case when j.job_type='final_export' and %(next)s='succeeded'
                      then private.finishing_export(j)
                      else private.input_current(j) and private.tender_current(j)
                        and private.match_current(j) and private.authoring_current(j)
                        and private.layout_current(j) and private.review_current(j) end
                 and case
                   when %(next)s in ('succeeded','failed') then
                     j.status='running' and j.actor_id=(select auth.uid())
                     and j.lease_until > clock_timestamp()
                   when %(next)s='running' then
                     j.status='queued' and j.actor_id=(select auth.uid())
                   when %(next)s='queued' then
                     private.active_colleague(j.actor_id) and (
                       j.status in ('failed','cancelled') or (j.status='running'
                       and (j.lease_until is null or j.lease_until <= clock_timestamp())))
                   when %(next)s='cancelled' then j.status in ('queued','running')
                   else false end
               returning id""",
            {
                "org": self.actor.org,
                "id": job.id,
                "revision": job.revision,
                "prior": job.status,
                "next": status,
                "step": step,
                "progress": progress,
                "duration": LEASE_SECONDS,
            },
        ).fetchone()
        if not row:
            # 即便上层捕获冲突，也不能提交本事务中先行写入的业务结果。
            self.conn.rollback()
            raise BusinessError(Code.JOB)
