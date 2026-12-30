# 固定原文和补遗锚点，验证重复内容不改确认，影响不明时保留上一版。
# 不依赖真实文档、当前时间或异步执行器。
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from apps.api.domain.changes import apply_changes, can_upload, diff, resolve
from apps.api.domain.clauses import build
from apps.api.domain.errors import BusinessError
from apps.api.domain.tenders import Clause, Line, Tender
from apps.api.domain.workflow import Stage
from apps.api.services.addenda import finalize


def _clause(document: int, text: str = "限价100万元", target: str = "", action: str = "") -> Clause:
    line = Line(
        "1",
        text,
        "第一章",
        "2.5",
        1,
        (0.1, 0.2, 0.9, 0.3),
        confidence="1",
        target=target,
        action=action,
    )
    return build(document, (line,), {}, ("*",))[0]


def test_duplicate_preserves_confirmation() -> None:
    old = replace(_clause(1), confirmed=True)
    duplicate = _clause(2, target="2.5", action="replace")
    assert not diff((old,), (duplicate,))
    assert apply_changes((old,), ()) == (old,)


def test_only_target_reopens() -> None:
    old = replace(_clause(1), confirmed=True)
    other = replace(old, id="other", line=replace(old.line, number="3.1"))
    new = _clause(2, "限价120万元", "2.5", "replace")
    changes = diff((old, other), (new,))
    assert len(changes) == 1 and changes[0].before == old and changes[0].after == new
    assert apply_changes((old, other), changes) == (new, other)
    assert apply_changes(
        (old, other), diff((old, other), (_clause(2, "撤销", "2.5", "delete"),))
    ) == (other,)


def test_no_matching_by_ref() -> None:
    old = replace(_clause(1), confirmed=True)
    new = _clause(2, "改为限价120万元")
    changes = diff((old,), (new,))
    assert changes[0].action == "uncertain" and apply_changes((old,), changes) == (old,)
    resolved = resolve((old,), changes, new.id, "replace", old.id)
    assert apply_changes((old,), resolved) == (new,)
    with pytest.raises(BusinessError):
        resolve((old,), changes, new.id, "replace", "unknown")


def test_deadline() -> None:
    opening = datetime(2026, 5, 6, 1, tzinfo=UTC)
    assert can_upload(opening, opening - timedelta(microseconds=1))
    assert not can_upload(opening, opening)
    assert not can_upload(None, opening)


def test_no_automatic_add_when_number_is_missing() -> None:
    old = _clause(1)
    new = _clause(2, action="add")
    change = diff((old,), (replace(new, line=replace(new.line, number="")),))
    assert change[0].action == "uncertain"
    assert apply_changes((old,), change) == (old,)


def test_pending_change_retains_prior_snapshot_and_resolved_change_reopens() -> None:
    old = replace(_clause(1), confirmed=True)
    state = Tender(1, 4, "updating", (), package="all", clauses=(old,))
    stages = (
        Stage.CONFIRMED,
        Stage.CONFIRMED,
        Stage.ACTIVE,
        Stage.LOCKED,
        Stage.LOCKED,
        Stage.LOCKED,
    )
    change = _clause(2, "将原条款改为 90 万元")
    updates = diff(state.clauses, (change,))
    held, held_stages = finalize(state, stages, updates)
    assert held_stages == stages and held.clauses == (old,) and held.status == "review_delta"
    corrected = resolve(state.clauses, updates, change.id, "replace", old.id)
    revised, reopened = finalize(held, stages, corrected)
    assert reopened == (
        Stage.ACTIVE,
        Stage.REVIEW,
        Stage.REVIEW,
        Stage.LOCKED,
        Stage.LOCKED,
        Stage.LOCKED,
    )
    assert revised.changes[0].before == old and revised.clauses == (change,)


def test_duplicate_target_is_not_last_writer_wins() -> None:
    old = _clause(1)
    first = _clause(2, "限价 101 万元", "2.5", "replace")
    second = replace(_clause(2, "限价 102 万元", "2.5", "replace"), id="d2-2")
    updates = diff((old,), (first, second))
    assert [item.action for item in updates] == ["uncertain", "uncertain"]
    assert apply_changes((old,), updates) == (old,)
    identified = resolve((old,), updates, first.id, "replace", old.id)
    with pytest.raises(BusinessError):
        resolve((old,), identified, second.id, "replace", old.id)


_HEADING = Line("1", "第一章 招标公告", "第一章", "", 1, (0.1, 0.1, 0.9, 0.2), confidence="1")


@pytest.mark.parametrize("explicit", [True, False])
def test_notice_keeps_original_second_line_anchor(explicit: bool) -> None:
    original = replace(_HEADING, ref="2", number="2.3", text="2.3 交货期：2026-11-30")
    old = replace(build(1, (original,), {}, ("*",))[0], confirmed=True)
    other = replace(_clause(1), confirmed=True)
    amendment = replace(
        _HEADING,
        ref="2",
        bbox=(0.1, 0.3, 0.9, 0.4),
        action="replace",
        number="2.3" if explicit else "",
        target="2.3" if explicit else "",
        text="第2.3条修改为交货期：2026-12-15" if explicit else "交货期调整为2026-12-15",
    )
    incoming = build(2, (_HEADING, amendment), {}, ("*",))
    changes = diff((old, other), incoming)
    assert [(d.action, d.after and d.after.line.ref) for d in changes] == [
        ("replace" if explicit else "uncertain", "2")
    ]
    assert changes[0].after == incoming[1] and incoming[1].line == amendment
    assert incoming[1].id == "d2-2" and old.id == "d1-2"
    assert changes[0].before == (old if explicit else None)
    assert apply_changes((old, other), changes) == (incoming[1] if explicit else old, other)


@pytest.mark.parametrize("text", ["第一章", "第一章 招标公告", "第一章　招标公告"])
def test_chapter_only_does_not_change_original(text: str) -> None:
    original = (replace(_clause(1), confirmed=True),)
    heading = build(2, (replace(_HEADING, text=text),), {}, ("*",))
    assert diff(original, heading) == ()


@pytest.mark.parametrize(
    "line",
    [
        replace(_HEADING, text="第一章 招标公告修改为另行通知"),
        replace(_HEADING, text="第一章 交货期调整为2026-12-15"),
        replace(_HEADING, text="第一章 招标公告，投标保证金不得低于10万元"),
        replace(_HEADING, text="交货期调整为2026-12-15"),
        replace(_HEADING, chapter="第二章"),
        replace(_HEADING, action="replace"),
        replace(_HEADING, target="2.3"),
        replace(_HEADING, number="2.3"),
        replace(_HEADING, is_table=True),
        replace(_HEADING, uncertain=True),
    ],
)
def test_substantive_or_ambiguous_first_line_still_needs_review(line: Line) -> None:
    incoming = build(2, (line,), {}, ("*",))
    changes = diff((_clause(1),), incoming)
    assert len(changes) == 1 and changes[0].action == "uncertain"
    assert changes[0].after == incoming[0]
