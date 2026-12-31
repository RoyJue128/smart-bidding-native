# 阶段六按来源单元格核价。偏离表中的阈值是比例，不能作为投标金额。
# 使用正式报价规则和合成的已确认报价，不修改原始说明或表格。
from dataclasses import replace

import pytest

from apps.api.domain.consistency import scan
from apps.api.domain.layouts import Segment
from apps.api.domain.matches import Offer, Price
from apps.api.domain.pricing import price_findings
from tests.test_review import source


def _amounts(text: str) -> list[tuple[str, int, str, int, int]]:
    cell = Segment("t-business", "cell", 6, 3, text)
    return [
        (issue.risk, issue.stage, issue.section, issue.row, issue.column)
        for issue in scan(replace(source(), parts=(cell,)))
        if issue.rule == "AMOUNT"
    ]


def test_omission_rule_is_not_an_amount() -> None:
    checks = price_findings(source().matched.offer, "488.00", "95", {"OMISSION": "d2-1"})
    reason = next(item.reason for item in checks if item.rule == "OMISSION")
    assert "15%" in reason
    assert _amounts(reason) == []


@pytest.mark.parametrize(
    "ratio", ["15%", "１５％", " 12.75 %", "８．０５　％", "+123.456％", "0.5 %"]
)
def test_percentage_does_not_leave_a_numeric_prefix(ratio: str) -> None:
    assert _amounts(f"达到总价 {ratio} 否决，投标报价 462.00 万元。") == []


@pytest.mark.parametrize(
    "text,risk",
    [
        ("达到总价 15％ 否决，投标报价 461.99 万元。", "red"),
        ("投标总价 4,620,001 元，缺漏阈值为总价 12.5 %。", "red"),
        ("投标总价 15 万元", "red"),
        ("投标总价 15", "amber"),
    ],
)
def test_real_quotes_keep_their_location(text: str, risk: str) -> None:
    assert _amounts(text) == [(risk, 4, "t-business", 6, 3)]


def test_exact_fifteen_wan_is_valid() -> None:
    data = source("投标报价 15 万元，人民币 150000 元。")
    actual = replace(data.matched, offer=Offer((Price("设备", "1", "15.00"),)))
    assert not any(i.rule == "AMOUNT" for i in scan(replace(data, matched=actual)))
