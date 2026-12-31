"""用同代号、不同语义的合成输入验证实际回环收包与业务候选。
只保存白名单词与核验结果，不保存问题、原文、请求号、请求体或密钥。
"""

import json
from dataclasses import dataclass, field, replace
from typing import Never

import pytest

from apps.api.clients import deepseek_wire
from apps.api.domain.authoring import Brief, Root, Score
from apps.api.domain.clauses import merge, scan
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import Point, QuestionContext
from apps.api.domain.tenders import Line
from tests.deepseek_semantic_stub import semantic_stub
from tests.deepseek_stub import Ledger, deepseek_stub

_QUESTION = QuestionContext(
    2, ("state:in_progress", "clauses:12", "confirmed:8", "critical:2"), ("s1",)
)
_LINE = Line("7", "投标有效期不得低于九十日。", "第二章", "1.1", 3, (0, 0, 1, 1), "1", "1")
_BRIEF = Brief("service", ("s1",), ("a1",), ("contract",))
_TARGET = Point("r1", "title", "现场人员培训及考核")
_TERM = Point("s1", "requirement", "培训期限不少于3天")
_EVIDENCE = Point("a1", "evidence", "合同签订页及验收报告")
_FORBIDDEN = (
    "合成客户",
    "身份样例",
    "某某有限公司",
    "123456789012345678",
    "fake@example.com",
    "测试项目名",
    "73265",
    "11111111111",
    "内部标识",
    "fake-private-token",
)


@pytest.fixture(autouse=True)
def no_external(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden() -> Never:
        pytest.fail("只允许本机替身")

    monkeypatch.setattr(deepseek_wire, "official", forbidden)


@dataclass
class _Gate(Ledger):
    points: tuple[Point, ...] = field(default=(), repr=False)


@dataclass
class _Capture:
    terms: list[tuple[str, ...]] = field(default_factory=list, repr=False)
    roles: list[tuple[str, str]] = field(default_factory=list)

    def check(self, body: bytes) -> bool:
        """只在接收时检查禁发数据。差异比较排除模型、消息封套和随机代号。"""
        if any(token in body.decode() for token in _FORBIDDEN):
            return False
        request = json.loads(json.loads(body)["messages"][1]["content"])
        data = request["data"]
        if "question" in data:
            self.terms.append(tuple(data["question"]["topics"]))
        if request["skill"] == "tender-clause-extract":
            self.terms.extend(tuple(item["topics"]) for item in data["facts"])
        for item in data.get("points", []):
            self.roles.append((item["ref"], item["kind"]))
            self.terms.append(tuple(item["terms"]))
        return True


def test_same_clause_different_deadline_and_prohibition_reach_real_http() -> None:
    capture = _Capture()
    with semantic_stub(check=capture.check) as stub:
        client = stub.client.bind(Ledger(stub))
        (first,) = client.extract((_LINE,))
        (second,) = client.extract((replace(_LINE, text="投标有效期不得低于120日。"),))
        (third,) = client.extract((replace(_LINE, text="投标有效期不得缩短。"),))
        assert (first.confidence, second.confidence, third.confidence) == (
            "72.00",
            "63.00",
            "54.00",
        )
        assert {first.ref, second.ref, third.ref} == {"7"}
        assert capture.terms == [
            ("投标有效期", "不得低于", "90日"),
            ("投标有效期", "不得低于", "120日"),
            ("投标有效期", "不得", "缩短"),
        ]


def test_new_condition_is_classified_but_does_not_remove_a_red_line() -> None:
    capture = _Capture()
    rows = (
        replace(_LINE, text="合同签订后10个工作日内必须完成培训。"),
        replace(_LINE, ref="8", text="*合同签订后不能分包，否则否决。"),
        replace(_LINE, ref="9", text="合同签订后必须完成培训。", template="范本"),
        replace(_LINE, ref="10", number="2.2", text="签订后10个工作日内必须完成培训。"),
    )
    with semantic_stub(check=capture.check) as stub:
        picks = stub.client.bind(Ledger(stub)).extract(rows)
        assert [item.ref for item in picks] == ["7", "8", "10"]
        assert all(item.confidence is None for item in picks)
        assert capture.terms[0] == ("合同", "签订", "后", "10工作日", "内", "必须", "完成", "培训")
        assert picks[0].section == picks[2].section == "sec-11"
        a, b, c, d = merge(scan(1, rows, ("*",)), {item.ref: item for item in picks})
        assert a.section == "sec-07" and a.risk == "amber"
        assert d.section == "sec-11" and d.risk == "amber"
        assert b.critical and b.table == "redlines" and b.risk == "red"
        assert c.table == "templates"


def test_omitting_a_local_low_confidence_candidate_cannot_clear_it() -> None:
    with deepseek_stub() as stub:
        stub.content = '{"candidates":[]}'
        (row,) = stub.client.bind(Ledger(stub)).extract((_LINE,))
        assert row.ref == _LINE.ref and row.confidence is not None and row.confidence == "80.00"


def test_chapter_goal_and_evidence_each_change_actual_draft() -> None:
    capture = _Capture()
    with semantic_stub(check=capture.check) as stub:
        gate = _Gate(stub, points=(_TARGET, _TERM, _EVIDENCE))
        first = stub.client.bind(gate)
        gate.points = (replace(_TARGET, text="现场设备巡检"), _TERM, _EVIDENCE)
        second = stub.client.bind(gate)
        gate.points = (*gate.points[:2], replace(_EVIDENCE, text="设备检测报告"))
        third = stub.client.bind(gate)
        a, b, c = (client.draft(_BRIEF) for client in (first, second, third))
        assert "培训" in a and "巡检" in b and "合同" in b and "检测报告" in c
        assert len({a, b, c}) == 3
        assert capture.roles == [("r1", "title"), ("s1", "requirement"), ("a1", "evidence")] * 3
        assert capture.terms[0] != capture.terms[3] == capture.terms[6]
        assert capture.terms[2] == capture.terms[5] != capture.terms[8]


def test_same_question_responds_to_bound_requirement_and_negation() -> None:
    capture = _Capture()
    with semantic_stub(check=capture.check) as stub:
        gate = _Gate(stub)
        answers = []
        for rule in ("允许分包", "不允许分包"):
            gate.points = (Point("s1", "requirement", rule),)
            answers.append(stub.client.bind(gate).ask("分包条件如何核对？", _QUESTION))
        assert capture.terms[0] == capture.terms[2]
        assert capture.terms[1::2] == [("允许", "分包"), ("不允许", "分包")]
        assert "允许分包" in answers[0] and "禁令" in answers[1]


def test_same_topic_opposite_actions_with_private_details_removed() -> None:
    capture = _Capture()
    junk = (
        "项目名称：测试项目名，客户：合成客户某某有限公司，联系人：身份样例，"
        "11111111111，fake@example.com，内部标识123456789012345678，报价73265元。"
    )
    with semantic_stub(check=capture.check) as stub:
        gate = _Gate(stub, points=(Point("s1", "requirement", "客户：合成客户，要求提供合同原件"),))
        skills = stub.client.bind(gate)
        rise = skills.ask(junk + "报价上调后如何核对？", _QUESTION)
        drop = skills.ask(junk + "报价下调后如何核对？", _QUESTION)
        assert "上调" in rise and "下调" in drop
        assert "上调" in capture.terms[0] and "下调" in capture.terms[2]
        assert capture.terms[1] == capture.terms[3]
        skills.extract((replace(_LINE, text=junk + _LINE.text),))
        assert "90日" in capture.terms[-1]


def test_advice_and_outline_use_only_mapped_points() -> None:
    capture = _Capture()
    with semantic_stub(check=capture.check) as stub:
        gate = _Gate(stub)
        for field in ("原件", "复印件"):
            gate.points = (Point("s1", "requirement", f"须提供证书{field}"),)
            reply = stub.client.bind(gate).advise(
                "gap-remediation-advisor", "CERTIFICATE", "red", ("certificate",)
            )
            assert field in reply
        gate.points = (_TARGET, _TERM)
        stub.client.bind(gate).plan((Root("r1", "service"),), (Score("s1", "service"),))
        assert capture.roles[-2:] == [("r1", "title"), ("s1", "requirement")]
        assert "考核" in capture.terms[-2] and "3天" in capture.terms[-1]


def test_deviation_distinguishes_comparator_from_entered_values() -> None:
    capture = _Capture()
    with semantic_stub(check=capture.check) as stub:
        gate = _Gate(
            stub,
            points=(
                Point("s1", "requirement", "最大输入功率≤700W"),
                Point("t1", "parameter", "功率：680W"),
            ),
        )
        reply = stub.client.bind(gate).advise(
            "deviation-table-draft", "POWER", "amber", ("powerW",)
        )
        assert "功率" in reply and "680" not in reply
        assert capture.terms == [("最大输入功率", "不高于", "700W"), ("功率", "680W")]
        gate.points = (Point("t1", "parameter", "抗风：12.5m/s"),)
        assert "抗风" in stub.client.bind(gate).advise(
            "deviation-table-draft", "WIND", "red", ("windMs",)
        )
        assert capture.terms[-1] == ("抗风", "12.5m/s")


def test_same_chapter_bound_measurement_changes_the_returned_sentence() -> None:
    capture = _Capture()
    with semantic_stub(check=capture.check) as stub:
        gate = _Gate(stub)
        drafts = []
        for phrase in ("故障响应时间不超过2小时", "故障响应时间不超过4小时"):
            gate.points = (
                Point("r1", "title", "现场故障响应流程"),
                Point("s1", "requirement", phrase),
                Point("a1", "evidence", "同类业绩合同 10kV"),
            )
            draft = stub.client.bind(gate).draft(_BRIEF)
            assert draft.startswith(f"评分要求：{phrase}。")
            assert "分派维修人员" in draft
            drafts.append(draft)
        assert drafts[0] != drafts[1]
        assert capture.terms[1][-1] == "2小时" and capture.terms[4][-1] == "4小时"
        assert capture.terms[2][-1] == capture.terms[5][-1] == "10kV"


def test_all_technical_parameters_stay_separate_from_requirement() -> None:
    capture = _Capture()
    brief = Brief("technical", ("s1",), ("a1",), ("contract", "powerW", "windMs", "shell"))
    with semantic_stub(check=capture.check) as stub:
        gate = _Gate(
            stub,
            points=(
                Point("r1", "title", "技术参数的检测与验收"),
                Point("s1", "requirement", "最大输入功率不得超过700W"),
                Point("a1", "evidence", "检测报告"),
                Point("t1", "parameter", "功率：680W"),
                Point("t2", "parameter", "抗风：12.5m/s"),
                Point("t3", "parameter", "外壳材质：铝合金"),
            ),
        )
        text = stub.client.bind(gate).draft(brief)
        assert text.startswith("评分要求：最大输入功率不得超过700W。")
        assert not any(word in text for word in ("680", "12.5", "铝合金", "达标"))
        assert capture.terms[3:] == [("功率", "680W"), ("抗风", "12.5m/s"), ("外壳材质", "铝合金")]


@pytest.mark.parametrize(
    "violation",
    (
        {"ref": "wrong-batch"},
        {"table": "redlines"},
        {"table": "templates"},
        {"section": "sec-13"},
        {"confidence": "99"},
        {"confirmed": True},
    ),
)
def test_new_candidate_cannot_claim_power_or_source(violation: dict[str, object]) -> None:
    with deepseek_stub() as stub:

        def respond(body: bytes) -> bool:
            request = json.loads(json.loads(body)["messages"][1]["content"])
            (fact,) = request["data"]["facts"]
            if fact["cue"] != "unclassified":
                return False
            candidate = {"ref": fact["ref"], "table": "supply", "section": "sec-11"}
            stub.content = json.dumps({"candidates": [{**candidate, **violation}]})
            return True

        stub.inspect = respond
        gate = _Gate(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).extract(
                (replace(_LINE, text="签订后10个工作日内必须完成培训。"),)
            )
        assert caught.value.code == Code.BAD
        assert gate.finished == [(gate.started[0][0], "rejected")]
        assert stub.authenticated == 1 and stub.content is not None
        stub.content = None
