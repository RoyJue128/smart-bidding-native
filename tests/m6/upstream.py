"""从真实已确认排版发起回退，再与正在排版时的人工改稿作对照。
只有后端处理完全退出后才核对旧任务和新正文，不使用时长推断发布。
"""

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.repositories.database import Unit
from tests.m2.service import Group
from tests.m2.wire import denied
from tests.m3.projects import locked
from tests.m3.wire import route, tables
from tests.m5.materials import FIRST
from tests.m5.observations import history
from tests.m5.observations import stored as manuscript
from tests.m5.sections import change, rollback
from tests.m5.wire import Book, book, confirm
from tests.m6.access import DEFAULT, obsolete, unavailable
from tests.m6.baseline import TEXT, Baseline
from tests.m6.jobs import stored
from tests.m6.probe import WAIT, Observed
from tests.m6.records import retained
from tests.m6.wire import EXPORT, View, draft, submit, view

EDIT = "排版尚未发布时保存的新版本。"


def _revoked(group: Group, page: Book, prior: View) -> None:
    assert page.states[3:] == ["in_progress", "needs_review", "needs_review"]
    with group.db.begin(group.peer_uid) as tx:
        assert list(tx.project(page.id).states) == page.states
    unavailable(group, page)
    form = {**draft(prior), "revision": page.revision}
    denied(group.first.post(route(page, EXPORT), json=form), 409, "STAGE_CONFLICT")


def restore(group: Group, base: Baseline, prior: View) -> View:
    """以实件确认后的章节回退替代临时启动前态，重确正文后必须重排。"""
    assert prior.status == "confirmed"
    snapshot = stored(group, prior)
    current = book(group.peer, prior)
    assert current.sections == base.book.sections
    changed = rollback(group, current, base.key)
    _revoked(group, changed, prior)
    history(group, changed, base.key, [FIRST, TEXT, FIRST])
    reviewed = change(group, changed, base.key, "confirmations", confirmed=True)
    updated = confirm(group, reviewed, 4)
    stale = view(group.peer, updated)
    assert stale.status == "stale" and stale.states[4:] == ["needs_review"] * 2
    obsolete(group, prior, stale)
    locked(group.peer, tables(group.peer, stale), 6)
    assert snapshot.proof and snapshot.docx and snapshot.pdf
    retained(group, snapshot)
    return stale


def late(group: Group, probe: Observed, base: Baseline, prior: View, stale: View) -> None:
    """旧版已生成 PDF 且未提交时保存正文，检查迟到任务失去续租与发布资格。"""
    with probe.hold("inspect") as gates:
        [gate] = gates
        ticket = submit(group, stale, DEFAULT)
        assert gate.entered.wait(WAIT)
        pending = stored(group, ticket)
        assert pending.status == "rendering" and pending.docx and not pending.pdf
        with group.db.begin(group.account.uid) as tx:
            claim = tx.job(ticket.job)
            assert claim.current and claim.status == "running"
        page = book(group.peer, ticket)
        changed = change(group, page, base.key, action="save", text=EDIT, confirmed=True)
        checkpoint = manuscript(group, changed)
    assert gate.finished.wait(WAIT)
    assert manuscript(group, changed) == checkpoint
    _revoked(group, changed, prior)
    history(group, changed, base.key, [FIRST, TEXT, FIRST, EDIT])
    for publish in (False, True):
        with pytest.raises(BusinessError), group.db.begin(group.account.uid) as unit:
            assert isinstance(unit, Unit)
            if publish:
                unit.transition(claim, "succeeded", "完成", 100)
            else:
                unit.renew_layout_job(claim.id, claim.revision)
    assert book(group.peer, changed) == changed
