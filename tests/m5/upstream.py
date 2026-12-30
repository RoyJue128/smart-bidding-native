"""检查阶段四的确定性渲染和上游实际变化引发的失效。
分别以独立的十进制预标、历史快照和同版失效证据为对照。
"""

from dataclasses import replace
from datetime import date

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.repositories.database import Unit
from tests.m2.assets import remove
from tests.m2.expiry import _yesterday
from tests.m2.rules import _form, _rules, _save
from tests.m2.service import Group
from tests.m2.wire import HISTORY, Asset, Bid, Change, denied, request
from tests.m3.projects import locked
from tests.m3.wire import route, tables
from tests.m4.decisions import _advance
from tests.m4.prices import offer, save
from tests.m4.wire import fetch
from tests.m5.materials import CHANGED, REVISED_UPPER, UPPER, altered
from tests.m5.observations import stored
from tests.m5.observer import Monitor
from tests.m5.outline import planned
from tests.m5.sections import draft
from tests.m5.wire import SECTIONS, STALE, Book, book, confirm, outline

FORMS = {"opening", "details", "business", "technical"}


def rendered(group: Group, page: Book, *, revised: bool = False) -> None:
    """核对四表、法定槽位与金额同源，并拒绝任何手写数字表和生成表格草稿的请求。"""
    total, upper = (CHANGED, REVISED_UPPER) if revised else ("462.00", UPPER)
    assert (page.totalWan, page.rmbUpper) == (total, upper)
    fixed = {c.mode: c for c in page.sections if c.mode in FORMS}
    assert fixed.keys() == FORMS
    assert all(total in row.human and upper in row.human for row in fixed.values())
    details = fixed["details"].human
    assert ("230.05" if revised else "230.00") in details
    assert total in details
    letter = next(c for c in page.sections if c.title == "投标函")
    assert letter.mode == "template" and "单位" in letter.fields
    assert "【待补充" in letter.human and not letter.draft
    for row in (*fixed.values(), letter):
        assert row.human and not row.draft and row.version >= 1
        path = route(page, f"sections/{row.id}")
        write = request(
            page.revision, version=row.version, action="save", text="手改", confirmed=True
        )
        assert group.first.put(path, json=write).status_code in {409, 422}
        body = request(page.revision, version=row.version)
        assert group.first.post(path + "/drafts", json=body).status_code in {409, 422}
    assert book(group.peer, page) == page


def pricing(group: Group, monitor: Monitor, prior: Book, key: str) -> Book:
    """更改真实单价并重走确认。失效时不得放出旧章，重建后重核人工正文和新表格。"""
    before = stored(group, prior)
    current = fetch(group.first, prior)
    assert current.status == "confirmed"
    updated = save(group.first, current, offer(*altered()))
    assert updated.totals.totalWan == CHANGED
    assert updated.states[2:] == ["needs_review"] * 4
    locked(group.peer, tables(group.peer, updated), 4)
    fresh = _advance(group, updated)
    stale = outline(group.first, fresh)
    assert stale.status == "stale" and not stale.nodes and not stale.coverage.ready
    denied(
        group.peer.get(route(stale, SECTIONS), params={"revision": stale.revision}),
        409,
        "STAGE_CONFLICT",
    )
    recovered = planned(group, monitor, stale)
    assert recovered.coverage.ready
    assert before.basis != stored(group, recovered).basis
    after = book(group.peer, confirm(group, recovered, 3))
    rendered(group, after, revised=True)
    old, new = prior.one(key), after.one(key)
    assert (new.human, new.version) == (old.human, old.version)
    assert not new.confirmed
    return after


def withdraw(group: Group, monitor: Monitor, page: Book, key: str, item: Bid) -> Book:
    """先确认真实召回，再撤回历史来源。禁止显示或采纳原草稿，保留人工正文和快照。"""
    with_refs = draft(group, monitor, page, key)
    current = with_refs.one(key)
    assert current.history and all(
        (r.id, r.revision) == (item.id, item.revision) for r in current.history
    )
    saved = stored(group, with_refs)
    remove(group, HISTORY, item)
    fresh = book(group.peer, with_refs)
    after = fresh.one(key)
    assert not after.history and not after.draft and not after.hints
    assert (after.version, after.human) == (current.version, current.human)
    for action in ("append", "replace"):
        form = request(
            fresh.revision, version=after.version, action=action, paragraph=1, confirmed=True
        )
        response = group.first.put(route(fresh, f"sections/{key}"), json=form)
        assert (response.status_code, response.json()["code"]) in {(409, STALE), (403, "FORBIDDEN")}
    assert stored(group, fresh) == saved
    return fresh


def rules(group: Group, page: Book, key: str) -> None:
    """只改规则版本，独立核对 F13 已改变上游匹配，旧正文和旧任务不得写回。"""
    prior = _rules(group.first)
    previous = stored(group, page)
    body = _form(prior, prior.certWarnDays, "90")
    _save(group.first, body, prior.revision + 1)
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        project = unit.project(page.id)
        assert project.revision == page.revision + 1
        match = unit.matching(page.id)
        assert match and match.rule_version == prior.revision + 1
        assert match.status == "ready" and match.revision == project.revision
        assert match.basis and project.states[2:] == ("needs_review",) * 4
        assert unit.authoring(page.id) == previous
    locked(group.first, tables(group.first, Change(id=page.id, revision=project.revision)), 4)
    form = request(
        page.revision,
        version=page.one(key).version,
        action="save",
        text="晚到的修改",
        confirmed=True,
    )
    reply = group.first.put(route(page, f"sections/{key}"), json=form)
    assert reply.status_code == 409 and reply.json()["code"] in {STALE, "STAGE_CONFLICT"}
    assert _rules(group.other) == prior


def expiry(group: Group, page: Book, key: str, report: Asset) -> None:
    """只在隔离库将已绑定的同版证书日期前移，普通正文推进也不可恢复失效证据。"""
    before = stored(group, page)
    _yesterday(group, report, date(2020, 1, 1))
    form = request(
        page.revision,
        version=page.one(key).version,
        action="save",
        text="不得据此复活已过期证书",
        confirmed=True,
    )
    denied(group.first.put(route(page, f"sections/{key}"), json=form), 409, STALE)
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        project = unit.project(page.id)
        assert project.revision == page.revision and unit.authoring(page.id) == before
    with pytest.raises(BusinessError) as error, group.db.begin(group.account.uid) as unit:
        assert isinstance(unit, Unit)
        unit.save_authoring(replace(before, revision=page.revision + 1, job=None), project.states)
    assert error.value.code == Code.STALE
