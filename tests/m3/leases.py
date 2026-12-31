"""在真实临时库上控制拆解的返回时刻，区分自然续租与受控失租。
只观察原发起人执行的真实续租事务，故意过期只作用于本轮第二个任务。
"""

from functools import partial
from threading import Event, Thread, current_thread
from unittest.mock import patch
from uuid import UUID

import pytest

from apps.api.clients.documents.split import LocalTenders
from apps.api.clients.offline import OfflineExtractor
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Job
from apps.api.domain.tenders import Split
from apps.api.domain.workflow import Actor
from apps.api.repositories.database import Unit
from apps.api.services import tender_tasks
from apps.api.services.tender_state import Inputs
from scripts.dev.local_stack import Stack
from tests.m1.leases import _lease
from tests.m1.scenarios import PROJECTS
from tests.m2.leases import PARSER_TIMEOUT, START_TIMEOUT, _observe, _state
from tests.m2.service import Group
from tests.m2.wire import Receipt, read
from tests.m3.materials import packages
from tests.m3.observations import FIRST, observe
from tests.m3.runtime import exercise
from tests.m3.wire import SCAN, finish, tables, upload

END_TIMEOUT = 120


class Paused(LocalTenders):
    def __init__(self) -> None:
        self.started = Event()
        self.release = Event()
        self.parsed = Event()
        self.closed = Event()

    def split(self, content: bytes, mime: str) -> Split:
        """占住本次租约到指定时点，再调用原始文档适配器，拒绝超时放行。"""
        self.started.set()
        if not self.release.wait(PARSER_TIMEOUT):
            raise RuntimeError("未能在租约核验后放行")
        result = super().split(content, mime)
        self.parsed.set()
        return result


def _stale(group: Group, claim: Job) -> None:
    for publish in (False, True):
        with pytest.raises(BusinessError) as rejected, group.db.begin(group.account.uid) as unit:
            assert isinstance(unit, Unit)
            if publish:
                unit.transition(claim, "succeeded", "完成", 100)
            else:
                unit.renew_tender_job(claim.id, claim.revision)
        assert rejected.value.code in (Code.STALE, Code.JOB, Code.DENIED)


def _expire(group: Group, identifier: int) -> Job:
    with group.db.begin(group.account.uid) as unit:
        assert isinstance(unit, Unit)
        claimed = unit.job(identifier, True)
        assert claimed.status == "running" and not claimed.expired
        _lease(unit.conn, claimed, 0)
    assert _state(group, identifier)[0].expired
    return claimed


def _check(group: Group, gate: Paused, lost: bool) -> None:
    renew = Unit.renew_tender_job
    execute = tender_tasks._execute
    workers: set[Thread] = set()
    calls: list[tuple[int, int, UUID]] = []

    def track(unit: Unit, identifier: int, revision: int) -> None:
        workers.add(current_thread())
        calls.append((identifier, revision, unit.actor.uid))
        renew(unit, identifier, revision)

    def run(db: Database, actor: Actor, inputs: Inputs, identifier: int) -> None:
        try:
            execute(db, actor, inputs, identifier)
        finally:
            gate.closed.set()

    with patch.object(Unit, "renew_tender_job", track), patch.object(tender_tasks, "_execute", run):
        receipt = read(group.first.post(PROJECTS, json=upload(packages())), Receipt, 202)
        try:
            assert gate.started.wait(START_TIMEOUT)
            job = _expire(group, receipt.job) if lost else _observe(group, receipt.job)
        finally:
            gate.release.set()
        assert gate.closed.wait(END_TIMEOUT) and gate.parsed.is_set()
        assert not any(worker.is_alive() for worker in workers)
    _stale(group, job)
    if lost:
        item = tables(group.first, receipt)
        assert item.status == "scanning" and not item.rows and not item.packages
        observe(group, item, ("scanning",))
        return
    assert len(calls) >= 2 and set(calls) == {(job.id, job.revision, group.account.uid)}
    result = finish(group.peer, receipt, SCAN)
    done, _, until = _state(group, job.id)
    assert done.revision == job.revision + 1 and until is None
    observe(group, result, FIRST)


def long_tasks(stack: Stack) -> None:
    """核对自然跨越首个到期点后只发布一次，已失租的真实解析结果不得落库。"""
    for lost in (True, False):
        gate = Paused()
        exercise(stack, gate, OfflineExtractor(), partial(_check, gate=gate, lost=lost))
