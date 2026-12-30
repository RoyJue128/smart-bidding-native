"""只在本轮临时 PostgreSQL 库验证任务发布的租约和事务原子性。
由另一连接锁住真实任务行，使用数据库的时刻和阻塞关系证明跨期。
"""

from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic, sleep
from uuid import UUID, uuid4

import psycopg
from psycopg import Connection

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Job
from apps.api.repositories.database import Unit
from tests.m1.scenarios import Member, queued

WAIT_SECONDS = 8
LEASE_MS = 2500
type Link = Connection[tuple[object, ...]]


def claim(db: Database, member: Member, title: str) -> Job:
    """以本轮成员建立并领取真实任务，返回运行快照。无法领取时停止验收。"""
    receipt = queued(db, member, title)
    with db.begin(member.uid) as tx:
        task = tx.job(receipt["job"], True)
        assert task.status == "queued" and not task.expired
        tx.transition(task, "running", "核对阶段清单", 50)
    with db.begin(member.uid) as tx:
        active = tx.job(task.id)
        assert active.status == "running" and not active.expired
        assert active.revision == task.revision + 1
        return active


def _publish(url: str, uid: UUID, task: Job, marker: str, ready: Queue[int]) -> None:
    # 在同一事务内先写可识别的业务结果，失败必须连同它一起回滚。
    with psycopg.connect(url, connect_timeout=5) as conn:
        unit = Unit(conn, uid)
        unit.new_project(marker, None)
        ready.put(conn.info.backend_pid)
        unit.transition(task, "succeeded", "项目空间已创建", 100)


def _reject(url: str, uid: UUID, task: Job, marker: str, ready: Queue[int]) -> None:
    try:
        _publish(url, uid, task, marker, ready)
    except BusinessError as error:
        assert error.code in (Code.JOB, Code.STALE)
        return
    raise AssertionError("无有效租约的事务提交了结果")


def _lease(conn: Link, task: Job, milliseconds: int | None) -> None:
    # 只改变本轮隔离任务的租约，不改版本、状态或任务拥有者。
    row = conn.execute(
        """update public.async_jobs
        set lease_until=clock_timestamp()+%s::integer * interval '1 millisecond'
        where id=%s and revision=%s and status='running' returning id""",
        (milliseconds, task.id, task.revision),
    ).fetchone()
    assert row == (task.id,)


def _expired(conn: Link, task: Job, waiter: int) -> None:
    deadline = monotonic() + WAIT_SECONDS
    observed = False
    while monotonic() < deadline:
        row = conn.execute(
            """select pg_backend_pid()=any(pg_blocking_pids(%s)),
            lease_until > clock_timestamp() from public.async_jobs where id=%s""",
            (waiter, task.id),
        ).fetchone()
        assert row is not None
        blocked, valid = row
        if not valid:
            assert observed and blocked, "未证实发布在有效期内等锁并跨过到期点"
            return
        observed = observed or bool(blocked)
        sleep(0.02)
    raise AssertionError("未观察到租约到期")


def _wait_across_expiry(url: str, uid: UUID, task: Job, marker: str) -> None:
    waiting: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool, psycopg.connect(url) as blocker:
        with blocker.transaction():
            Unit(blocker, uid)
            _lease(blocker, task, LEASE_MS)
        with blocker.transaction():
            Unit(blocker, uid)
            row = blocker.execute(
                "select id from public.async_jobs where id=%s for update", (task.id,)
            ).fetchone()
            assert row == (task.id,)
            result = pool.submit(_reject, url, uid, task, marker, waiting)
            _expired(blocker, task, waiting.get(timeout=WAIT_SECONDS))
        result.result(timeout=WAIT_SECONDS)


def _direct(url: str, db: Database, uid: UUID, task: Job, marker: str, scenario: str) -> None:
    if scenario == "有效租约":
        _publish(url, uid, task, marker, Queue())
    else:
        with psycopg.connect(url) as conn:
            Unit(conn, uid)
            _lease(conn, task, None if scenario == "空租约" else 0)
        with db.begin(uid) as tx:
            assert tx.job(task.id).expired
    _reject(url, uid, task, marker, Queue())


def verify_leases(url: str, db: Database, member: Member) -> None:
    """核对空租约、到期、等锁跨期和有效发布重放。未证实时序或结果不符即失败。"""
    for scenario in ("空租约", "到期", "等锁跨期", "有效租约"):
        task = claim(db, member, "租约验收")
        marker = "隔离结果" + uuid4().hex
        if scenario == "等锁跨期":
            _wait_across_expiry(url, member.uid, task, marker)
        else:
            _direct(url, db, member.uid, task, marker, scenario)
        with db.begin(member.uid) as tx:
            current = tx.job(task.id)
            produced = tx.projects(marker, "all")
            if scenario == "有效租约":
                assert len(produced) == 1 and current.status == "succeeded"
                assert current.revision == task.revision + 1 and not current.expired
            else:
                assert not produced and current.status == "running" and current.expired
                assert current.revision == task.revision
