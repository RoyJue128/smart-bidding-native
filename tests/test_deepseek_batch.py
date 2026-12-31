"""按物理批核对回环原始引用和记账，不读取任何真实文件或配置。
无确认终账或非模型故障时禁止接受部分结果。
"""

import json
from dataclasses import dataclass, field, replace
from uuid import UUID

import pytest

from apps.api.clients import deepseek_wire
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Line
from tests.deepseek_batch_stub import batch_stub
from tests.deepseek_stub import Ledger

_LINE = Line("1", "交付期限不得超过30日。", "交付", "1.1", 2, (0, 0, 1, 1), "1", "1")
_OPEN = replace(_LINE, ref="2", text="签订后10个工作日内必须完成培训。")
_ROWS = tuple(replace(_LINE, ref=str(7 + i * 3)) for i in range(85))


@dataclass
class _Gate(Ledger):
    recovered: list[tuple[int, tuple[str, ...], Code]] = field(default_factory=list)
    error: BusinessError | None = None

    def fallback(self, request: UUID, batch: int, refs: tuple[str, ...], code: Code) -> None:
        assert self.started[-1] == (request, "tender-clause-extract", batch)
        assert len(self.finished) == batch == self.stub.authenticated
        assert self.finished[-1][0] == request
        if self.error:
            raise self.error
        self.recovered.append((batch, refs, code))


@pytest.mark.parametrize(
    ("variant", "status", "code"),
    [
        ("length", "rejected", Code.BAD),
        ("truncated", "rejected", Code.BAD),
        ("timeout", "timeout", Code.OFFLINE),
        ("rate_limit", "failed", Code.BUSY),
    ],
)
def test_failed_middle_chunk_is_not_retried(variant: str, status: str, code: Code) -> None:
    with batch_stub(("numeric", variant, "normal")) as stub:
        gate = _Gate(stub)
        proposals = stub.client.bind(gate).extract(_ROWS)
        assert stub.sizes == [40, 40, 5]
        assert [batch for _, _, batch in gate.started] == [1, 2, 3]
        assert len({request for request, _, _ in gate.started}) == 3
        assert [request for request, _ in gate.finished] == [row[0] for row in gate.started]
        assert [state for _, state in gate.finished] == ["succeeded", status, "succeeded"]
        assert gate.recovered == [(2, tuple(row.ref for row in _ROWS[40:80]), code)]
        assert [row.ref for row in proposals] == [row.ref for row in _ROWS[:40] + _ROWS[80:]]
        assert [row.confidence for row in proposals] == ["62.00"] * 40 + ["72.00"] * 5


def test_all_rejected_and_valid_empty_are_distinct() -> None:
    with batch_stub(("rejected", "length", "rejected")) as stub:
        gate = _Gate(stub)
        assert stub.client.bind(gate).extract(_ROWS) == ()
        assert [ref for _, refs, _ in gate.recovered for ref in refs] == [r.ref for r in _ROWS]
        assert [status for _, status in gate.finished] == ["rejected"] * 3
    with batch_stub() as stub:
        gate = _Gate(stub)
        stub.content = '{"candidates":[]}'
        assert stub.client.bind(gate).extract((_LINE, _OPEN)) == ()
        assert gate.finished == [(gate.started[0][0], "succeeded")]
        assert not gate.recovered
    with batch_stub() as stub:
        direct = Ledger(stub)
        stub.content = '{"candidates":[]}'
        result = stub.client.bind(direct).extract((_LINE, _OPEN))
        assert [(item.ref, item.confidence) for item in result] == [("1", "80.00")]
        assert direct.finished == [(direct.started[0][0], "succeeded")]


@pytest.mark.parametrize("variant", ["failed", "unauthorized"])
def test_non_recoverable_error_stops_before_next_batch(variant: str) -> None:
    with batch_stub((variant,)) as stub:
        gate = _Gate(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).extract(_ROWS)
        assert caught.value.code == Code.OFFLINE and not gate.recovered
        assert gate.finished == [(gate.started[0][0], "failed")]
        assert stub.attempts == 1


@pytest.mark.parametrize("place", ["start_error", "finish_error", "error"])
@pytest.mark.parametrize("code", [Code.BAD, Code.OFFLINE, Code.BUSY, Code.DENIED])
def test_gate_failure_is_hard_even_with_matching_code(place: str, code: Code) -> None:
    with batch_stub(("length",)) as stub:
        gate = _Gate(stub)
        error = BusinessError(code)
        setattr(gate, place, error)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).extract(_ROWS)
        assert caught.value is error and not gate.recovered
        assert len(gate.finished) == stub.attempts == int(place != "start_error")


def test_preflight_failure_never_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(deepseek_wire, "_MAX_BYTES", 100)
    with batch_stub() as stub:
        gate = _Gate(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).extract((_LINE,))
        assert caught.value.code == Code.BAD
        assert not gate.recovered and not gate.started and not stub.attempts


def test_unknown_and_invalid_suggestions_are_local_to_the_row() -> None:
    with batch_stub(("mixed",)) as stub:
        gate = _Gate(stub)
        picks = stub.client.bind(gate).extract((_LINE, _OPEN))
        assert [(r.ref, r.confidence) for r in picks] == [("1", "62.00"), ("2", None)]
        assert (picks[1].table, picks[1].section) == ("supply", "sec-11")
        assert gate.finished == [(gate.started[0][0], "succeeded")]
        assert not gate.recovered


@pytest.mark.parametrize("protocol", [False, True])
def test_duplicate_and_invalid_known_refs_keep_only_local_evidence(protocol: bool) -> None:
    with batch_stub() as stub:

        def inspect(body: bytes) -> bool:
            facts = json.loads(json.loads(body)["messages"][1]["content"])["data"]["facts"]
            rows = [{"ref": f["ref"], "cue": f["cue"], "confidence": "61.12"} for f in facts]
            rows[1]["confidence"] = True
            rows.extend([rows[0], {"ref": "unknown"}, {"ref": None}, {"table": "redlines"}])
            stub.content = json.dumps({"candidates": rows})
            return True

        stub.inspect = inspect
        gate = _Gate(stub) if protocol else Ledger(stub)
        picks = stub.client.bind(gate).extract(_ROWS[:3])
        if isinstance(gate, _Gate):
            assert [(r.ref, r.confidence) for r in picks] == [(_ROWS[2].ref, "61.12")]
            assert not gate.recovered
        else:
            assert [r.ref for r in picks] == [r.ref for r in _ROWS[:3]]
            assert [r.confidence for r in picks] == ["80.00", "80.00", "61.12"]
        assert gate.finished == [(gate.started[0][0], "succeeded")]


def test_no_protocol_keeps_a_direct_call_strict_and_stops() -> None:
    with batch_stub(("normal", "length", "normal")) as stub:
        gate = Ledger(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).extract(_ROWS)
        assert caught.value.code == Code.BAD
        assert stub.sizes == [40, 40]
        assert [outcome for _, outcome in gate.finished] == ["succeeded", "rejected"]


def test_later_gate_refusal_cannot_reuse_the_previous_closed_request() -> None:
    refusal = BusinessError(Code.BUSY)

    class Revoked(_Gate):
        def before(self, skill: str, batch: int = 1) -> UUID:
            if batch == 3:
                raise refusal
            return super().before(skill, batch)

    with batch_stub(("normal", "rate_limit", "normal")) as stub:
        gate = Revoked(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).extract(_ROWS)
        assert caught.value is refusal
        assert gate.recovered == [(2, tuple(r.ref for r in _ROWS[40:80]), Code.BUSY)]
        assert stub.sizes == [40, 40]
        assert [state for _, state in gate.finished] == ["succeeded", "failed"]


@pytest.mark.parametrize("code", [Code.BAD, Code.BUSY, Code.OFFLINE])
def test_connection_configuration_failure_is_not_a_model_reply(
    monkeypatch: pytest.MonkeyPatch, code: Code
) -> None:
    error = BusinessError(code)

    def misconfigured() -> None:
        raise error

    with batch_stub() as stub:
        monkeypatch.setattr(stub.client, "_connection", misconfigured)
        gate = _Gate(stub)
        with pytest.raises(BusinessError) as caught:
            stub.client.bind(gate).extract((_LINE,))
        assert caught.value is error
        assert not gate.recovered and stub.attempts == 0
        assert gate.finished == [(gate.started[0][0], "failed")]


def test_budget_counts_escaped_bytes_and_preserves_input_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apps.api.clients import deepseek_extract

    monkeypatch.setattr(deepseek_extract, "_PAYLOAD_BUDGET", 1200)
    # 同一句内的引号在外层消息中再次转义。两行内层不足预算，外层合计超限。
    rows = tuple(replace(line, text="交付期限不得超过30日，" + '"设备"' * 20) for line in _ROWS[:3])
    with batch_stub() as stub:
        gate = _Gate(stub)
        result = stub.client.bind(gate).extract(rows)
        assert [item.ref for item in result] == [line.ref for line in rows]
        assert stub.sizes == [1, 1, 1]
        assert len(gate.finished) == len(stub.sizes)


@pytest.mark.parametrize("protocol", [False, True])
def test_invalid_classifications_cannot_replace_other_accepted_rows(protocol: bool) -> None:
    rows = (_LINE,) + tuple(replace(_OPEN, ref=str(index)) for index in range(2, 8))
    with batch_stub() as stub:

        def inspect(body: bytes) -> bool:
            facts = json.loads(json.loads(body)["messages"][1]["content"])["data"]["facts"]
            values = [{"ref": f["ref"], "table": "supply", "section": "sec-11"} for f in facts]
            values[0]["section"] = "sec-03"
            values[1].update(cue="unclassified", confidence=None)
            values[2]["table"] = "redlines"
            values[3]["section"] = "sec-13"
            values[4]["cue"] = "qualification"
            values[5]["confidence"] = "99"
            values[6].update(cue=None, confidence=None)
            stub.content = json.dumps({"candidates": values})
            return True

        stub.inspect = inspect
        gate = _Gate(stub) if protocol else Ledger(stub)
        picks = stub.client.bind(gate).extract(rows)
        expected = [("2", "sec-11", None), ("7", "sec-11", None)]
        actual = [(item.ref, item.section, item.confidence) for item in picks]
        if isinstance(gate, _Gate):
            assert actual == expected
            assert not gate.recovered
        else:
            assert actual == [("1", "sec-07", "80.00"), *expected]
        assert gate.finished == [(gate.started[0][0], "succeeded")]
