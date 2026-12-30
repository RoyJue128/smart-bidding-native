"""控制真实草稿在保存、回退和失租后的返回顺序。
等待相应 ASGI 请求和后台操作完整退出，拒绝以一次早读替代迟到检查。
"""

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Job
from apps.api.repositories.database import Unit
from tests.m1.scenarios import JOBS
from tests.m2.service import Group
from tests.m2.wire import Change, read, request
from tests.m3.leases import _expire
from tests.m3.wire import wait
from tests.m5.materials import FIRST
from tests.m5.observations import history, stored
from tests.m5.observer import TIMEOUT, Monitor
from tests.m5.sections import DRAFT, change, enqueue
from tests.m5.wire import Book, book, versions


def _reject(group: Group, job: Job) -> None:
    for publish in (True, False):
        with pytest.raises(BusinessError) as error, group.db.begin(group.account.uid) as unit:
            assert isinstance(unit, Unit)
            if publish:
                unit.transition(job, "succeeded", "完成", 100)
            else:
                unit.renew_authoring_job(job.id, job.revision)
        assert error.value.code in {Code.JOB, Code.STALE, Code.DENIED}


def lose(group: Group, monitor: Monitor, page: Book, key: str) -> Book:
    """在原持久任务运行时收紧到期点。失租不得发布，显式重试只能更新草稿。"""
    with monitor.pause(DRAFT):
        ticket = enqueue(group, page, key)
        assert monitor.started.wait(TIMEOUT)
        held = stored(group, ticket)
        lost = _expire(group, ticket.job)
    assert monitor.finished.wait(TIMEOUT)
    assert stored(group, ticket) == held
    _reject(group, lost)
    retry = group.first.post(f"{JOBS}/{lost.id}/retries", json=request(lost.revision))
    ack = read(retry, Change, 202)
    assert (ack.id, ack.revision) == (lost.id, lost.revision + 1)
    wait(group.first, ticket, DRAFT)
    ready = book(group.peer, ticket)
    assert ready.one(key).draft
    assert (ready.one(key).version, ready.one(key).human) == (
        page.one(key).version,
        page.one(key).human,
    )
    return ready


def late(group: Group, monitor: Monitor, page: Book, key: str, *, restore: bool) -> Book:
    """先取得运行中任务回执，再在同一项目保存或回滚，最后放行旧任务。"""
    prior = [snap.text for snap in versions(group.peer, page, key)]
    with monitor.pause(DRAFT):
        ticket = enqueue(group, page, key)
        assert monitor.started.wait(TIMEOUT)
        active = book(group.peer, ticket)
        with group.db.begin(group.account.uid) as unit:
            claim = unit.job(ticket.job)
            assert claim.status == "running" and claim.current
        if restore:
            saved = change(group, active, key, "restorations", sourceVersion=1, confirmed=True)
            expected = FIRST
        else:
            expected = "任务处理期间保存的人工修改。"
            saved = change(group, active, key, action="save", text=expected, confirmed=True)
        checkpoint = stored(group, saved)
    assert monitor.finished.wait(TIMEOUT)
    _reject(group, claim)
    assert stored(group, saved) == checkpoint
    assert book(group.peer, saved) == saved
    history(group, saved, key, [*prior, expected])
    return saved
