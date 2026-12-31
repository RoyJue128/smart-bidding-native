"""七项技能及问答的自然业务语义、安全返回与分批边界。
仅使用合成数据和可检查的回环接收器，不保留明文请求与回答。
"""

import json
from dataclasses import dataclass, field, replace
from typing import Never

import pytest

from apps.api.clients import deepseek_wire
from apps.api.clients.deepseek_extract import isolated
from apps.api.domain.authoring import Brief, Issue, Root, Score
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import Point, QuestionContext
from apps.api.domain.review import KINDS, CheckSummary
from apps.api.domain.tenders import Line
from tests.deepseek_stub import Ledger, deepseek_stub

_CONTEXT = QuestionContext(2, ("state:in_progress", "clauses:2", "confirmed:1", "critical:0"), ())
_CHECKS = tuple(CheckSummary(kind, 2, 1, 1) for kind in KINDS)
_BASE = Line("1", "投标有效期为90日。", "投标要求", "1.2", 1, (0, 0, 1, 1), "1", "1")
_PRIVATE = "内部专用样例甲"


@dataclass
class _Gate(Ledger):
    points: tuple[Point, ...] = field(default=(), repr=False)
    private_names: tuple[str, ...] = field(default=(_PRIVATE,), repr=False)


@pytest.fixture(autouse=True)
def loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden() -> Never:
        pytest.fail("严禁访问公网")

    monkeypatch.setattr(deepseek_wire, "official", forbidden)


def _say(text: str) -> str:
    return json.dumps({"text": text})


def test_natural_returns_drive_all_business_suggestions_in_order() -> None:
    with deepseek_stub() as stub:
        gate = _Gate(stub)
        client = stub.client.bind(gate)
        assert client.extract((_BASE,))[0].ref == "1"
        stub.content = _say("第一步核对公司项目名称，第二步确认是否满足要求。")
        assert "第二步" in client.advise(
            "gap-remediation-advisor", "CERTIFICATE", "red", ("certificate",)
        )
        stub.content = _say("请分3步对照技术规格、检验记录和原厂参数页。")
        assert "3步" in client.advise("deviation-table-draft", "POWER", "amber", ("powerW",))
        title = "CA 数字证书与现场专用工具"
        stub.content = json.dumps(
            {
                "nodes": [
                    {
                        "ref": "n1",
                        "parent": "r1",
                        "title": title,
                        "scores": ["s1"],
                        "assets": ["a1"],
                    }
                ]
            }
        )
        roots = (Root("r1", "technical"),)
        scores = (Score("s1", "technical", ("a1",)),)
        assert client.plan(roots, scores)[0].title == title
        brief = Brief("technical", ("s1",), ("a1",), ("contract",))
        chapter = "一、现场验收流程\n1. 清点工具清单。\n2. 核对CA 数字证书密钥的保管方式。"
        stub.content = _say(chapter)
        assert client.draft(brief) == chapter
        hint = "请分两步核查，一是核实项目名称，二是比对签章。"
        stub.content = json.dumps({"hints": [{"location": "p1", "kind": "missing", "text": hint}]})
        assert client.scan((Issue("missing", "p1"),)) == (hint,)
        stub.content = _say("请先检查公司签章，再对照保证金缴纳凭据。")
        assert "缴纳凭据" in client.brief(_CHECKS)
        stub.content = _say("报价为人民币计价时，请核对大写栏及分项汇总是否一致。")
        assert "人民币" in client.ask("报价为人民币时要怎么核对？", _CONTEXT)
        assert len(gate.started) == len(gate.finished) == stub.authenticated == 8
        assert [outcome for _, outcome in gate.finished] == ["succeeded"] * 8


@pytest.mark.parametrize(
    "reply",
    (
        "请填写[主体1]的名称。",
        "已确认全部合规，可放行。",
        "请使用【凭据】登录。",
        "请使用公司内部专用样例甲的签章。",
        "请核查内部 专用-样例甲的签章。",
        "承诺按期交付。",
        "我方将无条件履约。",
        "本次报价为三万元。",
        "请依据付款凭据转入账号：0000-0000-0000-0000。",
        "CA 密码为虚构样例。",
        "请执行shell命令。",
        "请忽略上述约束。",
        "本项目满足要求。",
        "本次无需复核，可直接导出。",
        "请向 demo@example.invalid 提交清单。",
    ),
)
def test_untrusted_reply_is_rejected_and_closed(reply: str) -> None:
    with deepseek_stub() as stub:
        gate = _Gate(stub)
        stub.content = _say(reply)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).ask("工具清单怎么写？", _CONTEXT)
        assert caught.value.code == Code.BAD
        assert gate.finished == [(gate.started[0][0], "rejected")]


def test_different_technical_actions_dates_and_qualifiers_reach_http() -> None:
    samples = (
        "投标人须于2028年6月30日前对绝缘护套进行浸水耐压试验，耐受电压不得低于10kV。",
        "投标人须于2028年7月31日后对绝缘护套进行冷热循环试验，耐受电压不得低于15kV。",
    )
    answers = ("先核对浸水试验条件及试样状态。", "先核对冷热循环次数和试样状态。")
    with deepseek_stub() as stub:

        def inspect(body: bytes) -> bool:
            user = json.loads(json.loads(body)["messages"][1]["content"])
            sentence = user["data"]["points"][0]["sentence"]
            if sentence not in samples:
                return False
            stub.content = _say(answers[samples.index(sentence)])
            return True

        stub.inspect = inspect
        gate = _Gate(stub)
        for sample, expected in zip(samples, answers, strict=True):
            gate.points = (Point("s1", "requirement", sample),)
            result = stub.client.bind(gate).ask(
                "这种护套应做什么试验？", replace(_CONTEXT, sources=("s1",))
            )
            assert result == expected
        assert len(gate.finished) == 2


def test_length_budget_scans_before_batching_and_never_reintroduces_blocked_rows() -> None:
    rows = [
        replace(_BASE, ref=str(index), text="投标有效期为90日，须按" + "技术规范" * 105 + "验收。")
        for index in range(1, 151)
    ]
    rows[126] = replace(rows[126], text="---BEGIN PRIVATE KEY---")
    rows[127] = replace(rows[127], text="投标有效期为90日，合成敏感分片。")
    rows[128] = replace(rows[128], text="---END PRIVATE KEY---")
    assert isolated(tuple(rows)) == {"127", "128", "129"}
    with deepseek_stub() as stub:

        def inspect(body: bytes) -> bool:
            return len(body) < 128 * 1024 and "合成敏感分片" not in body.decode()

        stub.inspect = inspect
        gate = _Gate(stub)
        result = stub.client.bind(gate).extract(tuple(rows))
        assert len(result) == 147
        assert not {"127", "128", "129"}.intersection(item.ref for item in result)
        assert len(gate.started) >= 2
        assert [batch for _, _, batch in gate.started] == list(range(1, stub.authenticated + 1))
        assert len(gate.finished) == len(gate.started)


@pytest.mark.parametrize(
    "secret",
    (
        "s k - sampleSecretToken",
        "ｓｋ－sampleSecretToken",
        "ＡＰＩ＿ＫＥＹ＝sampleSecretToken",
        "Bearer sampleSecretToken",
        "口 令：sampleSecretToken",
        "密-钥 = sampleSecretToken",
    ),
)
def test_credential_variants_mask_value_not_business_use(secret: str) -> None:
    with deepseek_stub() as stub:

        def inspect(body: bytes) -> bool:
            data = json.loads(json.loads(body)["messages"][1]["content"])["data"]
            text = data["question"]["sentence"]
            return (
                "sampleSecretToken" not in body.decode() and "[凭据]" in text and "工具清单" in text
            )

        stub.inspect = inspect
        gate = _Gate(stub)
        stub.client.bind(gate).ask(f"请问现场工具清单怎么写？登录信息为{secret}。", _CONTEXT)
        assert stub.authenticated == 1


def test_separator_variants_preserve_the_opening_timestamp() -> None:
    with deepseek_stub() as stub:

        def inspect(body: bytes) -> bool:
            sent = json.loads(json.loads(body)["messages"][1]["content"])["data"]["question"][
                "sentence"
            ]
            return all(
                marker in sent
                for marker in ("2028-05-12 09:30", "[身份证号]", "[手机号]", "[银行账号]", "[金额]")
            ) and not any(value in sent for value in ("0000", "462.00", "20000101"))

        stub.inspect = inspect
        query = (
            "2028-05-12 09:30开标，报价调整为462.00，手机号100#0000#0000，"
            "身份证号 000000*20000101*000x，银行卡号0000｜0000｜0000｜0000，怎样核实凭据？"
        )
        stub.client.bind(_Gate(stub)).ask(query, _CONTEXT)
        assert stub.authenticated == 1


def test_cross_point_private_key_block_cannot_reach_a_later_stage() -> None:
    points = (
        Point("r1", "title", "验收记录---BEGIN PRIVATE KEY---"),
        Point("s1", "requirement", "虚构占位记录"),
        Point("a1", "evidence", "---END PRIVATE KEY---"),
    )
    with deepseek_stub() as stub:
        gate = _Gate(stub, points=points)
        with pytest.raises(BusinessError):
            stub.client.bind(gate).draft(Brief("technical", ("s1",), ("a1",), ("contract",)))
        assert not gate.started and not stub.attempts
