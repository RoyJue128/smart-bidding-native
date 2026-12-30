# 将已核验的定稿清单、逐项决定、原输入及正式文件绑定为不可变快照。
# 只负责同一发布事务内的版本和授权。私桶字节读写与实际双格式内容校验由服务负责。
from dataclasses import asdict, replace
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Job
from apps.api.domain.review import FORMATS, Publication, Report
from apps.api.domain.workflow import check_object
from apps.api.repositories.decisions import DecisionStore
from apps.api.repositories.layouts import _HASH

_REQUEST = TypeAdapter(UUID)
_ID = TypeAdapter(int)
_PUBLISHED = """
select x.manifest from public.export_snapshots x
join public.projects p on (p.org_id,p.id)=(x.org_id,x.project_id)
join public.layout_configs c on (c.org_id,c.project_id,c.input_revision)=
    (x.org_id,x.project_id,x.input_revision)
join public.async_jobs j on (j.org_id,j.id)=(x.org_id,x.job_id)
where (x.org_id,x.project_id,x.id,x.job_id,x.input_revision)=(%s,%s,%s,%s,%s)
  and p.selected_package_name=x.package_name and c.details->>'package'=x.package_ref
  and exists (select from private.tender_snapshots t
      where (t.org_id,t.project_id,t.revision,t.selected_package)=
            (x.org_id,x.project_id,x.input_revision,x.package_ref)
        and t.phase='ready' and t.states[1]='confirmed'
        and exists (select from jsonb_array_elements(t.details->'packages') k
            where k->>'ref'=x.package_ref and k->>'name'=x.package_name))
  and c.details->'proof'->>'digest'=x.proof_id and c.status='confirmed' and c.last_diff_chars=0
  and j.status='succeeded' and j.revision=x.claim_revision+1
  and exists (select from public.audit_logs a where a.org_id=x.org_id
      and a.actor_id=x.created_by and a.created_at=x.created_at)
  and ((p.revision=x.input_revision+1 and p.status='review' and not p.is_historical_archive)
    or (p.revision=x.input_revision+2 and p.status='archived' and p.is_historical_archive
      and exists(select from private.project_archives b
        where (b.org_id,b.project_id,b.snapshot_id,b.mode)=
              (x.org_id,x.project_id,x.id,'submitted'))))
  and (select count(*) from public.project_stage_states s
    where s.org_id=p.org_id and s.project_id=p.id and s.state='confirmed'
    and s.input_revision=x.input_revision+1)=6
"""


def check_formats(formats: tuple[str, ...]) -> None:
    """输入已选择的格式，成功无返回。空、未知或重复的格式拒绝。"""
    if not formats or len(set(formats)) != len(formats) or set(formats) - set(FORMATS):
        raise BusinessError(Code.BAD)


def _manifest(state: Report) -> dict[str, object]:
    return {
        "proof": state.proof,
        "basis": state.basis,
        "package": state.package,
        "decisions": [w.id for w in state.waivers],
        "formats": list(state.formats),
        "files": [asdict(f) for f in state.files],
    }


class ExportStore(DecisionStore):
    def _check_output(self, state: Report) -> None:
        check_formats(state.formats)
        if sorted(file.format for file in state.files) != sorted(state.formats):
            raise BusinessError(Code.STALE)
        if len({f.artifact.key for f in state.files}) != len(state.files):
            raise BusinessError(Code.BAD)
        for file in state.files:
            check_object(self.actor, self.actor.org, file.artifact.key)
            if not _HASH.fullmatch(file.artifact.digest) or not 1 <= file.artifact.size <= 52428800:
                raise BusinessError(Code.BAD)

    def _verify_published(self, state: Report) -> None:
        self._check_output(state)
        row = self.conn.execute(
            _PUBLISHED, (self.actor.org, state.project, state.snapshot, state.job, state.revision)
        ).fetchone()
        if not row or row[0] != _manifest(state):
            raise BusinessError(Code.STALE)
        rows = self.conn.execute(
            """select o.format,f.object_key,o.sha256,o.byte_count from private.export_objects o
               join public.file_objects f on (o.org_id,o.project_id,o.file_id,o.input_revision)=
                   (f.org_id,f.project_id,f.id,f.revision)
               where o.org_id=%s and o.project_id=%s and o.snapshot_id=%s and f.active""",
            (self.actor.org, state.project, state.snapshot),
        )
        expected = {
            (f.format, f.artifact.key, f.artifact.digest, f.artifact.size) for f in state.files
        }
        if set(rows) != expected:
            raise BusinessError(Code.STALE)

    def _object(self, state: Report, file: Publication) -> None:
        item = file.artifact
        self.conn.execute(
            """with f as (
                insert into public.file_objects(org_id,project_id,revision,object_key)
                values (%s,%s,%s,%s) returning *
            )
            insert into private.export_objects(org_id,project_id,input_revision,snapshot_id,
                file_id,object_key,format,sha256,byte_count)
            select org_id,project_id,revision,%s,id,object_key,%s,%s,%s from f""",
            (
                self.actor.org,
                state.project,
                state.revision,
                item.key,
                state.snapshot,
                file.format,
                item.digest,
                item.size,
            ),
        )

    def _export_snapshot(self, state: Report, job: Job) -> int:
        row = self.conn.execute(
            """select request_id from public.async_jobs where org_id=%s and id=%s""",
            (self.actor.org, job.id),
        ).fetchone()
        if not row:
            raise BusinessError(Code.JOB)
        request = _REQUEST.validate_python(row[0], strict=True)
        decision = self._decision(state, request)[0]
        row = self.conn.execute(
            """insert into public.export_snapshots(org_id,project_id,input_revision,review_id,
                job_id,claim_revision,request_id,created_by,decision_id,package_ref,
                package_name,proof_id,manifest,created_at)
            select org_id,id,revision,%s,%s,%s,%s,%s,%s,%s,selected_package_name,%s,%s,
               transaction_timestamp() from public.projects
            where org_id=%s and id=%s and revision=%s and status='review' returning id""",
            (
                state.review,
                job.id,
                job.revision,
                request,
                self.actor.uid,
                decision,
                state.package,
                state.proof,
                Jsonb(_manifest(state)),
                self.actor.org,
                state.project,
                state.revision,
            ),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)
        return _ID.validate_python(row[0], strict=True)

    def _publish_export(self, state: Report, job: Job) -> Report:
        self._check_output(state)
        saved = replace(state, snapshot=self._export_snapshot(state, job))
        for file in saved.files:
            self._object(saved, file)
        # 插入对象时也可能等锁。推进前再次核对有效来源、项目、锁定的领取版和实际时刻。
        result = self.conn.execute(
            """update public.projects p set revision=p.revision+1
               from public.async_jobs j
               where (p.org_id,p.id,p.revision)=(%s,%s,%s)
                 and (j.org_id,j.id,j.revision)=(p.org_id,%s,%s) and j.project_id=p.id
                 and j.actor_id=(select auth.uid()) and j.status='running'
                 and private.review_current(j) and j.lease_until>clock_timestamp()""",
            (self.actor.org, state.project, state.revision, job.id, job.revision),
        )
        if result.rowcount != 1:
            raise BusinessError(Code.JOB)
        result = self.conn.execute(
            """update public.project_stage_states set state='confirmed',input_revision=%s,
              confirmed_by=coalesce(confirmed_by,%s),confirmed_at=coalesce(confirmed_at,clock_timestamp())
              where org_id=%s and project_id=%s and input_revision=%s
                and ((stage_no<6 and state='confirmed') or (stage_no=6 and state='in_progress'))""",
            (state.revision + 1, self.actor.uid, self.actor.org, state.project, state.revision),
        )
        if result.rowcount != 6:
            raise BusinessError(Code.STAGE)
        return saved
