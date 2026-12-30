# 阶段六扫描使用冻结章节和同版证据，测试数字、日期窗、实体与来源定位。
# 样本均为合成，规则判断不得采用技能结果。
from dataclasses import replace
from datetime import date

import pytest

from apps.api.domain.consistency import Inputs, scan
from apps.api.domain.layouts import Segment
from apps.api.domain.matches import Decision, Finding, Matching, Offer, Price
from apps.api.domain.review import KINDS, Report
from apps.api.domain.tenders import Clause, Line, Tender
from apps.api.domain.waivers import allowed


def source(*lines: str) -> Inputs:
    terms = ("公告日期：2026年4月14日", "招标人：示例采购部", "工期：90天", "投标有效期：120日")
    clauses = tuple(
        Clause(
            f"d1-{i}",
            1,
            Line(str(i), t, "第一章", str(i), 1, None),
            "format",
            "",
            "100",
            "amber",
            False,
            False,
            "rule",
            t,
            True,
        )
        for i, t in enumerate(terms, 1)
    )
    tender = Tender(1, 5, "ready", (), package="2", tender_code="P-01", clauses=clauses)
    matching = Matching(1, 5, 1, "2", "confirmed", "basis", Offer((Price("设备", "1", "462.00"),)))
    parts = tuple(Segment("r-d1-4", "paragraph", i, 0, t) for i, t in enumerate(lines, 1))
    return Inputs("本项目", date(2026, 5, 6), tender, matching, parts, ("历史示例项目",), False)


@pytest.mark.parametrize(
    "text,rule",
    [
        ("投标总价：462.01 万元", "AMOUNT"),
        ("投标报价：4620001元", "AMOUNT"),
        ("人民币肆佰陆拾壹万元整", "UPPER"),
        ("项目编号：P-02", "CODE"),
        ("招标人：另一采购部", "BUYER"),
        ("工期：91天", "DURATION"),
        ("投标有效期：90天", "VALIDITY"),
        ("与历史示例项目相同", "LEGACY"),
        ("项目名称：其他项目", "PROJECT"),
        ("落款日期：2026-04-13", "SIGN_DATE"),
        ("签署日期：2026年5月7日", "SIGN_DATE"),
        ("落款日期：2026年4月31日", "SIGN_DATE"),
    ],
)
def test_each_mismatch_is_located(text: str, rule: str) -> None:
    results = scan(source("章首", text))
    hit = next(i for i in results if i.rule == rule and i.risk == "red")
    assert hit.section == "r-d1-4" and hit.row == 2 and hit.stage == 4
    assert text not in hit.title


@pytest.mark.parametrize("day", ["2026-04-14", "2026年5月6日"])
def test_equal_edges_and_currency(day: str) -> None:
    items = scan(
        source(
            "投标总价：462.00万元，人民币肆佰陆拾贰万元整",
            "投标报价：4,620,000元",
            "工期90日，投标有效期：120天",
            f"落款日期：{day}",
            "项目编号：P-01，招标人：示例采购部",
        )
    )
    assert not [i for i in items if i.risk == "red"]
    assert {i.kind for i in items} == set(KINDS)
    assert any(i.rule == "SIGN_DATE" and i.risk == "green" for i in items)


def test_red_deferred_never_loses_original_risk() -> None:
    data = source("【待补充：日期】")
    finding = Finding("f1", "d1-1", "资格", "CERT", "red", "待核")
    decision = Decision("f1", "deferred", "先留至最终阶段核对")
    matches = replace(data.matched, findings=(finding,), decisions=(decision,))
    items = scan(replace(data, matched=matches, incomplete=True))
    deferred = next(i for i in items if i.kind == "deferred")
    assert (deferred.risk, deferred.finding, deferred.anchor_id) == ("red", "f1", "d1-1")
    assert any(i.rule == "LEGACY_UNVERIFIED" and i.risk == "amber" for i in items)
    assert any(i.rule == "PLACEHOLDER" and i.row == 1 for i in items)
    assert not allowed(Report(1, 5, "2", "proof", "basis", "ready", 1, items))


def test_table_position() -> None:
    parts = (
        Segment("t-details", "cell", 2, 1, "投标总价（万元）"),
        Segment("t-details", "cell", 2, 2, "462.01"),
        Segment("t-details", "cell", 2, 3, "人民币肆佰陆拾贰万元整"),
    )
    items = scan(replace(source(), parts=parts))
    assert any(
        i.rule == "AMOUNT" and i.risk == "red" and (i.row, i.column) == (2, 2) for i in items
    )


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("投标报价（小写）：人民币 4610000.00 元", "AMOUNT"),
        ("人民币：4610000元", "AMOUNT"),
        ("报价金额：461万元", "AMOUNT"),
        ("投标有效期自投标截止日起 91 日历天", "VALIDITY"),
        ("招标人名称为另一采购部", "BUYER"),
        ("落款时间：2026年04月13日", "SIGN_DATE"),
    ],
)
def test_additional_labeled_facts(text: str, rule: str) -> None:
    assert any(i.risk == "red" and i.rule == rule for i in scan(source(text)))


def test_legacy_evidence_never_reconstructed() -> None:
    data = source("项目名称：本项目，招标人：示例采购部。", "【甲方】", "来自旧库标题")
    data = replace(data, legacy=("本项目", "示例采购部", "【甲方】", "旧库标题"), incomplete=True)
    issues = scan(data)
    assert [(i.row, i.risk) for i in issues if i.rule == "LEGACY"] == [(3, "red")]
    assert any(i.rule == "LEGACY_UNVERIFIED" and i.risk == "amber" for i in issues)
    assert "旧库标题" not in str(issues)


def test_unsigned_or_ambiguous_dates_require_review() -> None:
    issue = next(i for i in scan(source()) if i.rule == "SIGN_DATE")
    assert issue.risk == "amber"
    data = replace(source("签署日期：2026-05-05"), opening=None)
    assert any(i.rule == "SIGN_DATE" and i.risk == "amber" for i in scan(data))


def test_reference_conflict_and_unknown_buyer() -> None:
    data = source("招标人：另一采购部。")
    updated = replace(data.tender, clauses=data.tender.clauses[2:])
    issues = scan(replace(data, tender=updated))
    assert any(i.rule == "BUYER" and i.risk == "amber" for i in issues)
    assert not any(i.rule == "BUYER" and i.risk == "red" for i in issues)
