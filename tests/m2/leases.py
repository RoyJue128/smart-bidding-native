"""在临时 PostgreSQL 中核验资料任务续租，使用数据库时刻和真实工作队列。
只控制解析返回时机。反例只调整本轮隔离任务的租约、状态或输入版本。
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from queue import Queue
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Parsed
from apps.api.domain.records import Job
from apps.api.repositories.database import Unit
from apps.api.services.history import archive
from tests.m1.leases import LEASE_MS, WAIT_SECONDS, _expired, _lease
from tests.m2.calibration import ControlledFields
from tests.m2.materials import certificate
from tests.m2.service import Group
from tests.m2.wire import ASSETS, Asset, read, upload, wait, write

LEASE_SECONDS = 60
HEARTBEAT = 20
START_TIMEOUT = 15
OBSERVE_TIMEOUT = LEASE_SECONDS + 10
PARSER_TIMEOUT = OBSERVE_TIMEOUT + START_TIMEOUT
TOLERANCE = 3


class SlowFields(ControlledFields):
    def __init__(self) -> None:
        self.entered = Event()
        self.release = Event()
        self.calls = 0

    def parse(self, content: bytes, mime: str, category: str) -> Parsed:
        """阻塞在本轮解析边界，收到放行后返回已知字段，超时中止。"""
        self.calls += 1
        self.entered.set()
        if not self.release.wait(PARSER_TIMEOUT):
            raise RuntimeError("未按预期放行解析")
        return super().parse(content, mime, category)


def _state(group: Group, identifier: int) -> tuple[Job, datetime, datetime | None]:
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Unit)
        job = tx.job(identifier, True)
        row = tx.conn.execute(
            "select clock_timestamp(),lease_until from public.async_jobs where id=%s",
            (identifier,),
        ).fetchone()
        assert row and isinstance(row[0], datetime)
        assert row[1] is None or isinstance(row[1], datetime)
        return job, row[0], row[1]


def _observe(group: Group, identifier: int) -> Job:
    job, now, original = _state(group, identifier)
    assert job.status == "running" and original
    assert LEASE_SECONDS - TOLERANCE < (original - now).total_seconds() <= LEASE_SECONDS
    deadline = monotonic() + OBSERVE_TIMEOUT
    previous = original
    while monotonic() < deadline:
        snapshot, now, expiry = _state(group, identifier)
        assert snapshot.status == "running" and snapshot.revision == job.revision
        assert expiry and expiry >= previous and expiry > now
        if expiry != previous:
            assert abs((expiry - previous).total_seconds() - HEARTBEAT) < TOLERANCE
            assert LEASE_SECONDS - TOLERANCE < (expiry - now).total_seconds() <= LEASE_SECONDS
            previous = expiry
        if now > original:
            assert previous > original
            return job
        sleep(0.4)
    raise AssertionError("未观察到跨越最初到期点")


def _reject(
    group: Group, uid: UUID, snapshot: Job, publish: bool, waiting: Queue[int] | None = None
) -> None:
    marker = "回滚校验" + uuid4().hex
    try:
        with group.db.begin(uid) as tx:
            assert isinstance(tx, Unit)
            if waiting is not None:
                waiting.put(tx.conn.info.backend_pid)
            if publish:
                tx.new_project(marker, None)
                tx.transition(snapshot, "succeeded", "完成", 100)
            else:
                tx.renew_library_job(snapshot.id, snapshot.revision)
    except BusinessError as error:
        assert error.code in (Code.JOB, Code.STALE, Code.DENIED)
    else:
        raise AssertionError("任务失效后仍能续租或发布")
    with group.db.begin(uid) as tx:
        assert not tx.projects(marker, "all")


def _blocked(group: Group, job: Job) -> None:
    before, _, expiry = _state(group, job.id)
    _reject(group, group.account.uid, job, False)
    _reject(group, group.account.uid, job, True)
    after, _, current = _state(group, job.id)
    assert after == before and current == expiry


def _slow(group: Group, fields: SlowFields) -> None:
    observed: list[tuple[int, int, UUID]] = []
    renew = Unit.renew_library_job

    def observe(tx: Unit, identifier: int, revision: int) -> None:
        # 计入每次调用，包括发布后任何被拒绝的多余尝试。数据库操作原样执行。
        observed.append((identifier, revision, tx.actor.uid))
        renew(tx, identifier, revision)

    with patch.object(Unit, "renew_library_job", observe):
        form = upload(certificate(), "长任务", category="qualification")
        receipt = write(group.first, ASSETS, form)
        try:
            assert fields.entered.wait(START_TIMEOUT)
            claimed = _observe(group, receipt.job)
        finally:
            fields.release.set()
        wait(group.first, receipt)
        calls = len(observed)
        assert calls >= 2 and set(observed) == {(claimed.id, claimed.revision, group.account.uid)}
        # 跨过下一个心跳点再查，避免仅凭最终状态推断续租线程已停止。
        sleep(HEARTBEAT + TOLERANCE)
        wait(group.peer, receipt)
        assert len(observed) == calls and fields.calls == 1
    done, _, until = _state(group, claimed.id)
    assert done.status == "succeeded" and done.revision == claimed.revision + 1 and until is None
    result = read(group.peer.get(f"{ASSETS}/{receipt.id}"), Asset)
    assert result.revision == receipt.revision and result.status == "pending_review"
    with group.db.begin(group.account.uid) as tx:
        successes = [
            entry
            for entry in tx.records(False, 1)
            if entry.action == "处理资料"
            and entry.target == f"任务 {claimed.id}"
            and entry.result == "成功"
        ]
        assert len(successes) == 1
    _blocked(group, claimed)


def _claimed(group: Group) -> Job:
    uid = group.account.uid
    with group.db.begin(uid) as tx:
        actor = tx.actor
        project = tx.new_project("本轮归档", None)
    sample = certificate()
    receipt = archive(
        group.db,
        actor,
        group.app.state.storage,
        uuid4(),
        project,
        "隔离归档",
        sample.body,
        sample.mime,
    )
    with group.db.begin(uid) as tx:
        task = tx.job(receipt["job"], True)
        assert task.status == "queued"
        tx.transition(task, "running", "解析中", 10)
    active, _, expiry = _state(group, task.id)
    assert active.status == "running" and expiry and not active.expired
    return active


def _lock_expiry(group: Group, task: Job, publish: bool) -> None:
    uid = group.account.uid
    with group.db.begin(uid) as tx:
        assert isinstance(tx, Unit)
        _lease(tx.conn, task, LEASE_MS)
    # 复用 M1 的阻塞观测。必须实证第二个事务到达时仍有效，等待期间才过期。
    waiting: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with group.db.begin(uid) as blocker:
            assert isinstance(blocker, Unit)
            assert blocker.job(task.id, True) == task
            result = pool.submit(_reject, group, uid, task, publish, waiting)
            _expired(blocker.conn, task, waiting.get(timeout=WAIT_SECONDS))
        result.result(timeout=WAIT_SECONDS)
    snapshot, _, _ = _state(group, task.id)
    assert snapshot.expired and snapshot.revision == task.revision


def _invalidate(group: Group, claimed: Job, reason: str) -> None:
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Unit)
        if reason == "changed":
            item = tx.job_entry(claimed.id, True)
            tx.save_entry(replace(item, revision=item.revision + 1, job=None))
        elif reason in ("cancelled", "reclaimed"):
            tx.transition(claimed, "cancelled", "已取消", claimed.progress)
            if reason == "reclaimed":
                tx.transition(tx.job(claimed.id, True), "queued", "等待", 0)
                tx.transition(tx.job(claimed.id, True), "running", "新领取", 10)
        else:
            assert reason == "expired"
            result = tx.conn.execute(
                "update public.async_jobs set lease_until=clock_timestamp() where id=%s",
                (claimed.id,),
            )
            assert result.rowcount == 1
    current, _, _ = _state(group, claimed.id)
    if reason == "changed":
        assert not current.current
    if reason == "reclaimed":
        assert current.status == "running" and current.revision > claimed.revision
    if reason == "expired":
        assert current.expired


def leases(group: Group, fields: SlowFields) -> None:
    """验证真实续租与停止，再用受控任务验证失败路径和事务回滚。"""
    _slow(group, fields)
    for publish in (False, True):
        _lock_expiry(group, _claimed(group), publish)
    for reason in ("expired", "changed", "cancelled", "reclaimed"):
        job = _claimed(group)
        _reject(group, group.peer_uid, job, False)
        _reject(group, group.peer_uid, job, True)
        _reject(group, group.other_uid, job, False)
        _invalidate(group, job, reason)
        _blocked(group, job)
