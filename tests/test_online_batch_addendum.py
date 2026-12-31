"""补遗只按条款内容与范围生效，纯结构标题不产生人工操作。
通过合成回环核对正常批、回退批和人工指定范围后的原件锚点。
"""

from dataclasses import replace

import pytest

from apps.api.domain.changes import diff
from apps.api.domain.clauses import scan
from apps.api.domain.tenders import Delta
from tests.test_online_batch_retry import _amend
from tests.test_online_tender_retry import P, _done, _line, _request, _retry, fixture

HEADING = replace(_line(1, "第一章 招标公告"), number="")
ORIGINAL = replace(_line(2, "交货期：2026-11-30"), number="2.3")
REVISED = replace(ORIGINAL, text="第2.3条修改为交货期：2026-12-15", target="2.3", action="replace")


@pytest.mark.parametrize("fallback", [False, True])
def test_only_date_amendment_requires_a_target(fallback: bool) -> None:
    original = replace(scan(2, (ORIGINAL,), ())[0], confirmed=True)
    with fixture((HEADING, REVISED)) as (client, stub, api):
        _amend(api.tx)
        tx = api.tx
        tx.tender.return_value = replace(tx.tender.return_value, clauses=(original,))
        if fallback:
            stub.body = b"{}"
        _retry(client)
        _done(client)
        assert [entry[4] for entry in api.committed] == [
            "started",
            "rejected" if fallback else "succeeded",
        ]
        state = tx.tender.return_value
        view = client.get(P + "/tables?revision=7").json()
        assert [d.after.id for d in state.changes] == ["d3-2"]
        (change,) = view["changes"]
        assert change["after"]["anchorId"] == "d3-2"
        assert change["after"]["fallback"] is fallback
        if fallback:
            assert state.status == "review_delta" and state.clauses == (original,)
            assert change["action"] == "uncertain" and change["before"] is None
            form = _request(7, anchorId="d3-2", action="replace", target=original.id)
            result = client.post(P + "/addendum-resolutions", json=form)
            assert result.status_code == 200 and result.json()["revision"] == 8
            state = tx.tender.return_value
        assert state.status == "ready" and state.changes[0].action == "replace"
        assert state.changes[0].before == original
        (current,) = state.clauses
        assert current.id == "d3-2" and current.line == REVISED
        assert current.fallback is fallback and not current.confirmed


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "第一章 招标公告，交货期调整为2026-12-15",
        "第一章 招标公告，输入功率不得超过680W",
        "第一章 招标公告，未响应将否决投标",
        "第一章 招标公告，★须提供检测报告",
    ],
)
def test_title_with_substance_is_preserved(text: str, fallback: bool) -> None:
    (item,) = scan(3, (replace(HEADING, text=text),), ("★",))
    incoming = replace(item, fallback=fallback)
    assert diff((), (incoming,)) == (Delta("uncertain", None, incoming),)
    if "否决" in text or "★" in text:
        assert incoming.critical and incoming.risk == "red"


@pytest.mark.parametrize("fallback", [False, True])
def test_isolated_or_uncertain_heading_still_needs_manual_review(fallback: bool) -> None:
    (item,) = scan(3, (HEADING,), ())
    row = replace(item, fallback=fallback)
    for pending in (
        replace(row, isolated=True),
        replace(row, critical=True, risk="red"),
        replace(row, critical=True, star=True, risk="red"),
        replace(row, line=replace(HEADING, uncertain=True)),
        replace(row, line=replace(HEADING, number="2.3")),
    ):
        assert diff((), (pending,)) == (Delta("uncertain", None, pending),)


@pytest.mark.parametrize(
    "source,confidence,fallback",
    [("ai", "61.00", False), ("rule", "80.00", False), ("rule", None, True)],
)
def test_heading_is_independent_of_candidate_metadata(
    source: str, confidence: str | None, fallback: bool
) -> None:
    (heading,) = scan(3, (HEADING,), ())
    incoming = replace(heading, source=source, confidence=confidence, fallback=fallback)
    assert diff((), (incoming,)) == ()
