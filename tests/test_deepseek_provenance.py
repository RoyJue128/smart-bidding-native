"""用合成条款和回环 HTTP 核对协议候选及服务保存的来源。
断言只比较本地行号、分类、置信度和记账状态，不记录报文。
"""

import json
from dataclasses import replace

import pytest

from apps.api.domain.errors import Code
from tests.deepseek_stub import Stub, deepseek_stub
from tests.test_deepseek_batch import _Gate
from tests.test_online_tender_retry import _done, _line, _retry, fixture

_LINES = tuple(_line(i, "输入功率不得超过680W。") for i in (3, 7, 10, 18, 22))
_ROWS = (*_LINES[:-1], replace(_LINES[-1], confidence="0.53"))


def _respond(stub: Stub, mode: str) -> None:
    def inspect(body: bytes) -> bool:
        facts = json.loads(json.loads(body)["messages"][1]["content"])["data"]["facts"]
        rows = [{"ref": f["ref"], "cue": f["cue"], "confidence": "98.00"} for f in facts]
        rows[1]["confidence"] = "61.25"
        invalid = [{**rows[0], "confidence": True}, rows[2], rows[2], {"ref": "outside"}]
        variants = {
            "mixed": [rows[4], *invalid, rows[1]],
            "omitted": [rows[4], rows[1]],
            "empty": [],
            "invalid": invalid,
        }
        stub.content = json.dumps({"candidates": variants[mode]})
        return True

    stub.inspect = inspect


@pytest.mark.parametrize("mode", ["mixed", "omitted", "empty", "invalid"])
def test_protocol_returns_only_accepted_refs_in_source_order(mode: str) -> None:
    with deepseek_stub() as stub:
        _respond(stub, mode)
        gate = _Gate(stub)
        proposals = stub.client.bind(gate).extract(_ROWS)
        expected = [("7", "61.25"), ("22", "53.00")] if mode in ("mixed", "omitted") else []
        assert [(row.ref, row.confidence) for row in proposals] == expected
        assert stub.authenticated == 1
        if mode == "invalid":
            assert gate.finished == [(gate.started[0][0], "rejected")]
            assert gate.recovered == [(1, tuple(line.ref for line in _ROWS), Code.BAD)]
        else:
            assert gate.finished == [(gate.started[0][0], "succeeded")]
            assert not gate.recovered


@pytest.mark.parametrize("mode", ["mixed", "omitted", "empty", "invalid"])
def test_retry_keeps_local_rows_without_misattributing_them(mode: str) -> None:
    with fixture(_ROWS) as (client, stub, api):
        _respond(stub, mode)
        _retry(client)
        _done(client)
        saved = api.tx.tender.return_value.clauses
        accepted = {"7", "22"} if mode in ("mixed", "omitted") else set()
        assert [row.line.ref for row in saved] == [line.ref for line in _ROWS]
        assert [row.source for row in saved] == [
            "ai" if line.ref in accepted else "rule" for line in _ROWS
        ]
        assert all(row.table == "supply" and not row.confirmed for row in saved)
        assert [row.fallback for row in saved] == [mode == "invalid"] * len(_ROWS)
        scores = ["80.00", "61.25" if accepted else "80.00", "80.00", "80.00", "53.00"]
        expected = [None] * len(_ROWS) if mode == "invalid" else scores
        assert [row.confidence for row in saved] == expected
        terminal = "rejected" if mode == "invalid" else "succeeded"
        assert [record[4] for record in api.committed] == ["started", terminal]
        assert stub.authenticated == 1
