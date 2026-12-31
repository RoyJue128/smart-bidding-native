# 仅限本机一次性库的终审并发验证。在同一领取版等锁跨过到期点，并实测重领竞争。
# 延迟到达的旧结果必须连同快照、文件登记和审计一起回滚，不允许旧任务完成新领取。
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.records import Job
from apps.api.domain.review import Report
from apps.api.domain.workflow import States
from apps.api.repositories.database import Postgres


def _wait(db: Postgres, uid: UUID, candidate: Report, states: States) -> Job:
    assert candidate.job
    with db.begin(uid) as tx:
        job = tx.job(candidate.job, True)
        assert not job.expired and job.status == "running"
        tx.conn.execute(
            """update public.async_jobs set lease_until=clock_timestamp()
               +interval '0.8 seconds' where id=%s""",
            (job.id,),
        )
    with db.begin(uid) as waiting, ThreadPoolExecutor(1) as pool:
        with db.begin(uid) as holder:
            assert not holder.job(job.id, True).expired
            attempt = pool.submit(waiting.save_review, candidate, states)
            holder.conn.execute("select pg_sleep(0.95)")
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            attempt.result(timeout=4)
    return job


def verify_reclaim(db: Postgres, uid: UUID, candidate: Report, states: States) -> None:
    """传入临时库、测试账号、待发布结果和目标阶段，复核过期及旧领取整单拒绝。"""
    job = _wait(db, uid, candidate, states)
    with db.begin(uid) as tx:
        expired = tx.job(job.id, True)
        assert expired.expired and tx.project(candidate.project).revision == candidate.revision
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_review_job(job.id, job.revision)
        tx.transition(expired, "queued", "重试", expired.progress)
        tx.transition(tx.job(job.id, True), "running", "重领", expired.progress)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(uid) as tx:
        tx.save_review(candidate, states)
        tx.log(uuid4(), "旧领取", f"项目/{candidate.project}", "成功")
        tx.transition(job, "succeeded", "完成", 100)
    with db.begin(uid) as tx:
        latest = tx.job(job.id)
        assert latest.revision == job.revision + 2 and latest.status == "running"
        assert tx.project(candidate.project).revision == candidate.revision
        assert not tx.conn.execute("select 1 from private.export_objects").fetchone()
        assert not tx.conn.execute(
            "select 1 from public.audit_logs where action='旧领取'"
        ).fetchone()
