"""仅在隔离库人为控制持久化边界，验证同版重领与锁后过期。
正式服务仍执行转换、复验、保存和回滚，不跳过任何步骤。
"""

from unittest.mock import patch
from uuid import UUID

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.review import Report
from apps.api.domain.workflow import States
from apps.api.repositories.database import Unit
from tests.m1.leases import _lease
from tests.m2.leases import _state
from tests.m2.service import Group
from tests.m3.leases import _expire
from tests.m3.wire import wait
from tests.m6.jobs import _retry
from tests.m6.probe import WAIT
from tests.m7.objects import candidates, removed, retained
from tests.m7.prepare import Case
from tests.m7.probe import Probe
from tests.m7.publish import enqueue, finish, pending, physical
from tests.m7.wire import Page


def reclaim(group: Group, probe: Probe, sample: Case, ready: Page) -> Page:
    """完成两次真实双格式转换，只允许同一人最新有效领取者完成一次发布。"""
    count = len(probe.results)
    with candidates(group) as keys:
        current = _replace_claim(group, probe, ready)
    retained(group, probe, current, keys)
    assert len(probe.results) == count + 2
    physical(group, probe, sample, current)
    return current


def _replace_claim(group: Group, probe: Probe, ready: Page) -> Page:
    with probe.hold(2) as gates:
        old, new = gates
        ticket, body = enqueue(group, ready, ("docx", "pdf"))
        assert old.entered.wait(WAIT)
        before = pending(group, ready, ticket)
        prior = _expire(group, ticket.job)
        _retry(group, prior)
        assert new.entered.wait(WAIT)
        active = _state(group, ticket.job)[0]
        assert active.current and not active.expired and active.revision == prior.revision + 2
        for uid, revision in (
            (group.peer_uid, active.revision),
            (group.account.uid, prior.revision),
        ):
            with pytest.raises(BusinessError), group.db.begin(uid) as tx:
                assert isinstance(tx, Unit)
                tx.renew_review_job(ticket.job, revision)
        with group.db.begin(group.account.uid) as tx:
            assert isinstance(tx, Unit)
            tx.renew_review_job(ticket.job, active.revision)
        old.release.set()
        assert old.finished.wait(WAIT)
        assert pending(group, ready, ticket) == before
        assert _state(group, ticket.job)[0] == active
    return finish(group, probe, ticket, body, ready)


def rollback(group: Group, probe: Probe, sample: Case, ready: Page) -> Page:
    """在写快照后、推进任务前令租约过期。整单回滚后须能从原任务重试。"""
    save = Unit.save_review
    attempts: list[int] = []

    def expire(tx: Unit, state: Report, states: States, request: UUID | None = None) -> Report:
        saved = save(tx, state, states, request)
        if saved.status != "published":
            return saved
        assert state.job
        claim = tx.job(state.job, True)
        assert saved.snapshot
        attempts.append(saved.snapshot)
        _lease(tx.conn, claim, 0)
        return saved

    with candidates(group) as failed, patch.object(Unit, "save_review", expire):
        ticket, body = enqueue(group, ready, ("docx",))
        wait(group.first, ticket, "final_export", "failed")
    assert len(attempts) == 1
    pending(group, ready, ticket)
    removed(group, probe, ready, failed)
    with candidates(group) as success:
        _retry(group, _state(group, ticket.job)[0])
        current = finish(group, probe, ticket, body, ready)
    assert set(failed).isdisjoint(success)
    retained(group, probe, current, success)
    assert current.snapshot not in attempts
    physical(group, probe, sample, current)
    return current
