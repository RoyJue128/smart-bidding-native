"""以同章授权条件为边界验证建议草稿，金额和技术实参不冒充招标要求。
覆盖来源错配、方向反转、无依据、换单位及旧版人工保护，全部使用合成文本。
"""

from dataclasses import replace

import pytest

from apps.api.domain.authoring import Brief, Node, Section
from apps.api.domain.errors import BusinessError
from apps.api.domain.matches import Matching, Offer, Parameter, Price
from apps.api.domain.skill_points import chapter, related
from apps.api.domain.writing import inspect_draft, suggestion
from tests.test_online_service import STATE

NODE = Node("n1", "r1", "故障响应与培训", ("d2-19", "d2-20"))
INFO = Brief("service", ("s1", "s2"))
REPLY = "招标要求：故障响应时间不超过2小时。"
BASE = replace(STATE.clauses[0], table="scoring", confirmed=True)
FIRST = replace(
    BASE, text="故障响应时间不超过2小时", line=replace(BASE.line, text="故障响应时间不超过2小时")
)
SECOND = replace(
    BASE,
    id="d2-20",
    text="培训期限不少于3天",
    line=replace(BASE.line, ref="20", text="培训期限不少于3天"),
)
TENDER = replace(STATE, clauses=(FIRST, SECOND))


def test_numeric_requirement_stays_in_independent_draft() -> None:
    human = Section("n1", 1, "人工正文")
    text = REPLY + "评分要求：培训期限不少于3天。"
    checked, issues = inspect_draft(text, INFO, TENDER, node=NODE)
    section = suggestion(human, checked, (), issues, ("请核对缺失依据。",))
    assert section.draft.startswith(text) and section.human == human.human
    assert section.version == 1 and not section.confirmed and "【待补充" in section.draft


@pytest.mark.parametrize(
    "wrong",
    [
        "故障响应时间不超过3小时",
        "故障响应时间不少于2小时",
        "故障响应时间超过2小时",
        "故障响应时间不超过120分钟",
        "故障响应时间不超过2天",
        "培训期限不超过2小时",
        "我方承诺故障响应时间不超过2小时",
        "我方故障响应时间不超过2小时",
        "报价2万元",
        "试运行时间2小时",
        "故障响应时间不超过两天",
        "培训期限不少于3天，报价2元",
        "故障响应时间不超过2小时且已经达标",
        "故障响应时间不超过2小时或3小时",
    ],
)
def test_no_mixing_or_unsupported_promise(wrong: str) -> None:
    with pytest.raises(BusinessError):
        inspect_draft("招标要求：" + wrong + "。", INFO, TENDER, node=NODE)


def test_unauthorized_or_unrelated_source_is_not_numeric_evidence() -> None:
    for row in (
        replace(FIRST, confirmed=False),
        replace(FIRST, line=replace(FIRST.line, package="2")),
        replace(FIRST, line=replace(FIRST.line, uncertain=True)),
        replace(FIRST, table="templates"),
    ):
        with pytest.raises(BusinessError):
            inspect_draft(REPLY, INFO, replace(TENDER, clauses=(row, SECOND)), node=NODE)
    with pytest.raises(BusinessError):
        inspect_draft(REPLY, INFO, TENDER, node=replace(NODE, scores=("d2-20",)))
    with pytest.raises(BusinessError):
        inspect_draft(REPLY, Brief("service", history=("h1",)), TENDER)


def test_select_relevant_source_and_omit_prices() -> None:
    assert related([FIRST, SECOND], "培训期限是多久？", 4) == (SECOND,)
    offer = Offer((Price("合成", "1", "789.12"),), (Parameter("powerW", "680"),))
    matched = Matching(1, 7, 0, "1", "confirmed", "", offer)
    points = chapter(replace(NODE, title="技术方案"), TENDER, matched)
    assert [item.ref for item in points] == ["r1", "s1", "s2", "t1"]
    assert points[1].text == FIRST.text and points[2].text == SECOND.text
    assert points[-1].text == "功率：680W" and "789.12" not in repr(points)


def test_conflicting_same_subject_needs_manual_check() -> None:
    alternative = replace(SECOND, text="故障响应时间不超过4小时")
    with pytest.raises(BusinessError):
        inspect_draft(REPLY, INFO, replace(TENDER, clauses=(FIRST, alternative)), node=NODE)


@pytest.mark.parametrize("word", ["九十", "90"])
def test_can_restate_exact_days_but_cannot_make_a_promise(word: str) -> None:
    row = replace(FIRST, text=f"投标有效期不少于{word}日")
    source = replace(TENDER, clauses=(row, SECOND))
    known = "招标要求：投标有效期不少于90日。"
    text, _ = inspect_draft(known, INFO, source, node=NODE)
    assert text.startswith(known)
    for invalid in (
        known.replace("90日", "90工作日"),
        known.replace("不少于", "不超过"),
        known + "我方保证满足。",
    ):
        with pytest.raises(BusinessError):
            inspect_draft(invalid, INFO, source, node=NODE)
