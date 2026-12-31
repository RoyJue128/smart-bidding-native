"""仅经受控回环验证协议封套和精度，各项断言不输出包内容。
不读取环境，不连接模型，不保存收到的原文与回复。
"""

import json
from dataclasses import dataclass
from typing import Never

import pytest

from apps.api.clients import deepseek_wire
from apps.api.domain.errors import BusinessError, Code
from tests import test_deepseek as skills
from tests.deepseek_batch_stub import batch_stub
from tests.deepseek_stub import Ledger, deepseek_stub
from tests.test_deepseek_batch import _LINE, _Gate

_ANSWER = '{"text":"请核对项目原文。"}'


@pytest.fixture(autouse=True)
def no_public(monkeypatch: pytest.MonkeyPatch) -> None:
    def deny() -> Never:
        pytest.fail("只允许本地替身")

    monkeypatch.setattr(deepseek_wire, "official", deny)


@pytest.mark.parametrize("variant", ["gzip", "identity", "metadata", "fenced"])
def test_eight_calls_accept_safe_variants(variant: str) -> None:
    with batch_stub((variant,) * 8) as stub:
        gate = Ledger(stub)
        order = skills._invoke(stub.client.bind(gate))
        assert stub.calls == list(order)
        assert stub.identity == [True] * 8
        assert gate.finished == [(request, "succeeded") for request, _, _ in gate.started]


@pytest.mark.parametrize(
    "variant",
    ["corrupt", "truncated", "multi", "oversized", "expanded", "trailing", "unsupported", "short"],
)
def test_compression_limits_and_framing(variant: str) -> None:
    with batch_stub((variant,)) as stub:
        gate = _Gate(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).ask("如何核对原文？", skills._CONTEXT)
        assert caught.value.code == Code.BAD
        assert gate.finished == [(gate.started[0][0], "rejected")]
        assert stub.identity == [True] and not gate.recovered


@pytest.mark.parametrize(
    "field",
    [
        {"function_call": {"name": "unauthorized"}},
        {"tool_calls": [{"type": "function"}]},
        {"refusal": "拒绝"},
        {"error": "异常"},
    ],
)
def test_active_message_metadata_is_never_used(field: dict[str, object]) -> None:
    with batch_stub() as stub:
        message = {"role": "assistant", "content": _ANSWER, **field}
        choice = {"message": message, "finish_reason": "stop"}
        stub.body = json.dumps({"choices": [choice]}).encode()
        gate = Ledger(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
        assert caught.value.code == Code.BAD
        assert gate.finished == [(gate.started[0][0], "rejected")]


@pytest.mark.parametrize(
    "template",
    [
        "解释{answer}",
        "{answer}{answer}",
        "~~~json\n{answer}\n~~~",
        "```json\n{answer}",
        "```json\n{answer}\n```说明",
        "```json\n{answer}\n{answer}\n```",
        "```text\n{answer}\n```",
        "```json\n{answer}\n```\n```json\n{answer}\n```",
        '```json\n{{"text":"请核实。","text":"再核实。"}}\n```',
    ],
)
def test_no_partial_json_repair(template: str) -> None:
    with batch_stub() as stub:
        stub.content = template.format(answer=_ANSWER)
        gate = Ledger(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
        assert caught.value.code == Code.BAD
        assert gate.finished == [(gate.started[0][0], "rejected")]


@pytest.mark.parametrize(
    ("literal", "expected"),
    [
        ("75.01", "75.01"),
        ("0", "0.00"),
        ("99.99", "80.00"),
        ('"72.35"', "72.35"),
        ("true", None),
        ("null", None),
        ("-1", None),
        ("100.01", None),
        ("72.001", None),
        ("72.00000000000000001", None),
        ('"NaN"', None),
        ("1e99999", None),
        ("NaN", None),
        ("Infinity", None),
    ],
)
def test_confidence_is_finite_bounded_decimal(literal: str, expected: str | None) -> None:
    with batch_stub() as stub:

        def inspect(body: bytes) -> bool:
            (fact,) = json.loads(json.loads(body)["messages"][1]["content"])["data"]["facts"]
            row = {"ref": fact["ref"], "cue": fact["cue"], "confidence": "VALUE"}
            stub.content = json.dumps({"candidates": [row]}).replace('"VALUE"', literal)
            return True

        stub.inspect = inspect
        gate = Ledger(stub)
        client = stub.client.bind(gate)
        if expected is not None:
            assert client.extract((_LINE,))[0].confidence == expected
            assert gate.finished == [(gate.started[0][0], "succeeded")]
        else:
            with pytest.raises(BusinessError) as caught:
                client.extract((_LINE,))
            assert caught.value.code == Code.BAD
            assert gate.finished == [(gate.started[0][0], "rejected")]


def test_socket_read_timeout_after_send_is_distinct_from_http_timeout() -> None:
    with deepseek_stub(timeout=0.15) as stub:
        gate = _Gate(stub)
        stub.delay = 0.4
        assert stub.client.bind(gate).extract((_LINE,)) == ()
        assert stub.authenticated == 1 and stub.status == 200
        assert gate.finished == [(gate.started[0][0], "timeout")]
        assert gate.recovered == [(1, (_LINE.ref,), Code.OFFLINE)]


@dataclass
class _Project(_Gate):
    project_terms: tuple[str, ...] = ()
    private_names: tuple[str, ...] = ()


def test_short_project_terms_do_not_block_normal_prose_or_numbering() -> None:
    with batch_stub() as stub:
        gate = _Project(stub, project_terms=("项目", "1"))
        stub.content = json.dumps({"text": '1) 请核对项目原文中的"计量单位"和百分号（%）。'})
        answer = stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
        assert "计量单位" in answer


@pytest.mark.parametrize("reply", ["请向拟丙核对。", "请向拟-丙核对。", "请核对“拟丙”。"])
def test_short_personal_name_still_rejected_when_it_overlaps(reply: str) -> None:
    with batch_stub() as stub:
        gate = _Project(stub, project_terms=("拟丙",), private_names=("拟丙",))
        stub.content = json.dumps({"text": reply})
        with pytest.raises(BusinessError):
            stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
        assert gate.finished == [(gate.started[0][0], "rejected")]


@pytest.mark.parametrize(
    "reply", ["占比为12%。", "占比为三十％。", "报价为（1）万元。", "交货期（3）天。"]
)
def test_punctuation_does_not_authorize_values(reply: str) -> None:
    with batch_stub() as stub:
        gate = Ledger(stub)
        stub.content = json.dumps({"text": reply})
        with pytest.raises(BusinessError):
            stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
        assert gate.finished == [(gate.started[0][0], "rejected")]


def test_project_terms_stay_local_and_short_private_names_win() -> None:
    terms = ("合成专案乙", "内部虚构丙")
    private = ("拟丙",)
    with batch_stub() as stub:
        gate = _Project(stub, project_terms=terms, private_names=private)

        def inspect(body: bytes) -> bool:
            content = json.loads(body)["messages"][1]["content"]
            return "验收报告" in content and not any(term in content for term in terms + private)

        stub.inspect = inspect
        client = stub.client.bind(gate)
        assert client.ask("合成专案乙由拟丙接收，内部虚构丙如何核对验收报告？", skills._CONTEXT)
        stub.content = json.dumps({"text": "请核对合成 专案-乙的验收报告。"})
        with pytest.raises(BusinessError):
            client.ask("如何核对验收报告？", skills._CONTEXT)
        assert [state for _, state in gate.finished] == ["succeeded", "rejected"]


def test_old_gate_does_not_receive_a_short_name_exception() -> None:
    @dataclass
    class Legacy(Ledger):
        private_names: tuple[str, ...] = ("项目",)

    with batch_stub() as stub:
        gate = Legacy(stub)
        stub.content = _ANSWER
        with pytest.raises(BusinessError):
            stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
        assert gate.finished == [(gate.started[0][0], "rejected")]


def test_short_title_normal_usage_and_explicit_echo() -> None:
    with batch_stub() as stub:
        gate = _Project(stub, project_terms=("项目", "CA"))
        client = stub.client.bind(gate)
        stub.content = _ANSWER
        assert "项目原文" in client.ask("如何核对？", skills._CONTEXT)
        for text in ("项目标题为项目。", "请检查“项目”。", "请核对编号为CA的材料。"):
            stub.content = json.dumps({"text": text})
            with pytest.raises(BusinessError):
                client.ask("如何核对？", skills._CONTEXT)
        assert [state for _, state in gate.finished] == ["succeeded"] + ["rejected"] * 3


def test_matching_a_structural_ref_is_not_matching_free_text() -> None:
    with batch_stub() as stub:
        gate = _Project(stub, private_names=("n1", "r1", "s1", "a1"))
        client = stub.client.bind(gate)
        (node,) = client.plan(skills._ROOTS, skills._SCORES)
        assert node.ref == "n1" and node.parent == "r1"
        stub.content = json.dumps(
            {
                "nodes": [
                    {
                        "ref": "n1",
                        "parent": "r1",
                        "scores": ["s1"],
                        "assets": ["a2"],
                        "title": "技术响应",
                    }
                ]
            }
        )
        with pytest.raises(BusinessError):
            client.plan(skills._ROOTS, skills._SCORES)
        assert [state for _, state in gate.finished] == ["succeeded", "rejected"]


def test_non_extract_skills_never_register_their_own_fallback() -> None:
    with batch_stub(("length", "rate_limit", "timeout")) as stub:
        gate = _Gate(stub)
        client = stub.client.bind(gate)
        for code in (Code.BAD, Code.BUSY, Code.OFFLINE):
            with pytest.raises(BusinessError) as caught:
                client.advise("gap-remediation-advisor", "LIMIT", "amber", ("price",))
            assert caught.value.code == code
        assert not gate.recovered
        assert [state for _, state in gate.finished] == ["rejected", "failed", "timeout"]


@pytest.mark.parametrize(
    "text",
    ["交货期：（3）工作日。", "培训期：（2）年。", "占比为三十（%）。", "报价为（4）万。"],
)
def test_ordinal_after_colon_cannot_disguise_quantity(text: str) -> None:
    with batch_stub() as stub:
        gate = Ledger(stub)
        stub.content = json.dumps({"text": text})
        with pytest.raises(BusinessError):
            stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
        assert gate.finished == [(gate.started[0][0], "rejected")]


def test_numbered_phrases_and_punctuation_without_quantity() -> None:
    with batch_stub() as stub:
        gate = _Project(stub, project_terms=("项目", "1"))
        text = (
            "1. 日期应与原件核对。\n2）检查项目清单中的「单位」。顺序如下：1）核对，2）补正。"
            "\n3、项目概况。\n4）分项明细。\n5. 个人证件应核对。"
        )
        stub.content = json.dumps({"text": text})
        assert text in stub.client.bind(gate).ask("如何核对？", skills._CONTEXT)
