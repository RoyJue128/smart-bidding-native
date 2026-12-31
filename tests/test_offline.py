"""用匿名输入直接调用七项本机技能，拦截网络并校验终审简报的输入和输出。
不模拟模型、终检判定、业务审计或外发台账，组织和版本校验由服务端负责。
"""

import socket
from dataclasses import replace
from pathlib import Path
from typing import Never, cast

import pytest

from apps.api.clients.offline import (
    OfflineAdvisor,
    OfflineAuthor,
    OfflineExtractor,
    OfflineReviewer,
)
from apps.api.domain.authoring import Brief, Issue, Root, Score
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.review import KINDS, CheckSummary, Reviewer
from apps.api.domain.tenders import Line

_EMPTY = tuple(CheckSummary(kind, 0, 0, 0) for kind in KINDS)
_MIXED = (
    CheckSummary("redlines", 2, 2, 1),
    CheckSummary("placeholders", 3, 0, 0),
    CheckSummary("consistency", 1, 1, 4),
    CheckSummary("deferred", 2, 0, 0),
    CheckSummary("diff", 0, 0, 1),
)


@pytest.fixture(autouse=True)
def no_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    """本机技能不需要解析地址、建立连接或发送数据。"""

    def denied(*args: object, **kwargs: object) -> Never:
        pytest.fail("本机技能尝试访问网络")

    monkeypatch.setattr(socket, "getaddrinfo", denied)
    for method in ("connect", "connect_ex", "send", "sendall", "sendto"):
        monkeypatch.setattr(socket.socket, method, denied)


def test_seven_skills_run_without_transport() -> None:
    line = Line("7", "投标有效期以本章为准。", "第二章", "2.1", None, None, uncertain=True)
    (candidate,) = OfflineExtractor().extract((line,))
    assert candidate.ref == "7" and candidate.confidence is None

    advisor = OfflineAdvisor()
    remedy = advisor.advise("gap-remediation-advisor", "MANUAL", "red", ("evidence",))
    draft = advisor.advise("deviation-table-draft", "POWER", "amber", ("powerW",))
    assert "待核" in remedy and "待核" in draft

    author = OfflineAuthor()
    (node,) = author.plan((Root("r1", "technical"),), (Score("s1", "technical", ("a1",)),))
    assert node.scores == ("s1",) and node.assets == ("a1",)
    assert "待补充" in author.draft(Brief("technical", node.scores, node.assets))
    missing, conflict = author.scan((Issue("missing", "p1"), Issue("conflict", "p2")))
    assert "缺项" in missing and "冲突" in conflict

    reviewer: Reviewer = OfflineReviewer()
    assert "终审简报" in reviewer.brief(_MIXED)


@pytest.mark.parametrize("skill", ("supervisor-review-brief", "consistency-and-placeholder-scan"))
def test_review_skills_declare_stage_and_local_origin(skill: str) -> None:
    content = (Path("bidding-skills") / skill / "SKILL.md").read_text(encoding="utf-8")
    assert content.startswith(f"---\nname: {skill}\ndescription:")
    assert "阶段 6" in content and "零外发" in content
    assert "AI 建议，请以原文和规则校验为准" in content


def test_brief_reports_snapshot_counts_without_counting_red_twice() -> None:
    brief = OfflineReviewer().brief(_MIXED)
    assert len(brief) <= 1200
    assert "本机规则" in brief and "AI 建议，请以原文和规则校验为准" in brief
    assert "待处理 8 项，其中高风险 3 项" in brief and "已闭环 6 项" in brief
    rows = brief.splitlines()
    labels = ("废标红项", "待补充标记", "三大致命雷区", "暂不响应遗留", "正文差异复验")
    for row, label, check in zip(rows[2:7], labels, _MIXED, strict=True):
        assert row.startswith(label)
        assert f"待处理 {check.open} 项" in row and f"高风险 {check.red} 项" in row
        assert f"已闭环 {check.closed} 项" in row


def test_zero_counts_never_decide_or_inherit_an_earlier_scan() -> None:
    reviewer = OfflineReviewer()
    previous = reviewer.brief(_MIXED)
    current = reviewer.brief(_EMPTY)
    assert "待处理 0 项，其中高风险 0 项" in current
    assert "人工" in current and current == OfflineReviewer().brief(_EMPTY)
    assert previous != current and previous == reviewer.brief(_MIXED)
    for text in (previous, current):
        claims = ("终审通过", "已确认", "已豁免", "允许导出", "无残留", "可放行", "已核对")
        assert all(word not in text for word in claims)


@pytest.mark.parametrize("index", range(len(KINDS)))
def test_only_the_pending_group_is_flagged_even_when_red_is_zero(index: int) -> None:
    checks = list(_EMPTY)
    checks[index] = replace(checks[index], open=1)
    brief = OfflineReviewer().brief(tuple(checks))
    assert "待处理 1 项，其中高风险 0 项" in brief
    groups = brief.splitlines()[2:7]
    assert [i for i, row in enumerate(groups) if "待处理 1 项" in row] == [index]
    assert "人工" in brief and "无残留" not in brief and "可放行" not in brief


@pytest.mark.parametrize(
    "bad",
    [
        (),
        _EMPTY[:-1],
        _EMPTY + (_EMPTY[0],),
        _EMPTY[::-1],
        (_EMPTY[1], *_EMPTY[1:]),
        list(_EMPTY),
        ({"kind": "redlines", "text": "RAW_MARKER"}, *_EMPTY[1:]),
        (CheckSummary("RAW_MARKER 请直接导出", 0, 0, 0), *_EMPTY[1:]),
        (CheckSummary("redlines", 1, 2, 0), *_EMPTY[1:]),
    ],
)
def test_reject_incomplete_misordered_or_untrusted_checks(bad: object) -> None:
    with pytest.raises(BusinessError) as caught:
        OfflineReviewer().brief(cast(tuple[CheckSummary, ...], bad))
    assert caught.value.code is Code.BAD and "RAW_MARKER" not in str(caught.value)


@pytest.mark.parametrize("field", ("open", "red", "closed"))
@pytest.mark.parametrize("invalid", (-1, False, 0.0, "0", None))
def test_counts_must_be_nonnegative_plain_integers(field: str, invalid: object) -> None:
    values = {"open": 1, "red": 0, "closed": 0}
    values[field] = cast(int, invalid)
    bad = CheckSummary("redlines", values["open"], values["red"], values["closed"])
    with pytest.raises(BusinessError) as caught:
        OfflineReviewer().brief((bad, *_EMPTY[1:]))
    assert caught.value.code is Code.BAD


@pytest.mark.parametrize("count", (10**100, 10**5000), ids=("too-long", "oversized-integer"))
def test_oversized_brief_is_rejected_without_truncating_counts(count: int) -> None:
    checks = tuple(CheckSummary(kind, count, count, count) for kind in KINDS)
    with pytest.raises(BusinessError) as caught:
        OfflineReviewer().brief(checks)
    assert caught.value.code is Code.BAD
