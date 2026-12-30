"""用独立预标核对终审摘要和放行，防止复选格式或重扫掩盖旧决定。
在单元入口验证验收器本身，后续真实流程须逐页从正式接口重新计算。
"""

import pytest

from tests.m7.wire import CHECKS, REASON, SHORT, Check, Issue, Page, Summary, Waiver, summary


def _held() -> Page:
    rows = [
        Issue(
            id=f"item-{number}",
            kind=kind,
            rule="example",
            title="待复核",
            stage=4,
            risk="red" if number == 0 else "amber",
            state="open",
            section="",
            row=0,
            column=0,
            anchorId="",
            finding="",
            hint="",
            waiver=None,
        )
        for number, kind in enumerate(CHECKS[:4])
    ]
    checks = [
        Check(kind=kind, open=int(number < 4), closed=0, red=int(number == 0))
        for number, kind in enumerate(CHECKS)
    ]
    return Page(
        id=1,
        revision=12,
        inputRevision=12,
        package="1",
        proofId="p",
        states=["confirmed"] * 5 + ["in_progress"],
        status="ready",
        review=3,
        job=None,
        summary=Summary(open=4, red=1, closed=0, legacy=2),
        checks=checks,
        issues=rows,
        brief="本机测试汇总",
        canExport=False,
        snapshot=None,
        formats=[],
        files=[],
    )


def test_double_counting_cannot_pass() -> None:
    item = _held()
    summary(item)
    item.summary.open += item.summary.red
    with pytest.raises(AssertionError):
        summary(item)


def test_deferred_requires_handling() -> None:
    item = _held()
    item.issues[0].risk = "amber"
    item.summary.red = item.checks[0].red = 0
    summary(item)
    item.canExport = True
    with pytest.raises(AssertionError):
        summary(item)


def test_waiver_boundary() -> None:
    assert len(SHORT) == 7 and len(REASON) == 8


@pytest.mark.parametrize(
    ("green", "waived", "expected"),
    [((1, 3), (), 0), ((1,), (), 1), ((3,), (), 1), ((1,), (3,), 1), ((), (3,), 2)],
)
def test_legacy_totals(green: tuple[int, ...], waived: tuple[int, ...], expected: int) -> None:
    item = _held()
    for index in green + waived:
        row = item.issues[index]
        if index in green:
            row.state = "closed"
            row.risk = "green"
        else:
            row.state = "waived"
            row.waiver = Waiver(id=1, issue=row.id, reason=REASON, alias="演练", at="2026-01-01")
        item.checks[index].closed = 1
        item.checks[index].open = 0
        item.summary.closed += 1
        item.summary.open -= 1
    item.summary.legacy = expected
    summary(item)
    item.summary.legacy += 1
    with pytest.raises(AssertionError):
        summary(item)
