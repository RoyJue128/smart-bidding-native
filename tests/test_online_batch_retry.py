"""以合成条款和回环 HTTP 从旧项目 10% 任务重试。
只核对原锚点、批次和终账，不记录请求或响应正文。
"""

import json
from dataclasses import replace
from unittest.mock import MagicMock

import pytest

from apps.api.domain.clauses import scan
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.workflow import Stage
from tests.deepseek_stub import Stub
from tests.test_online_tender_retry import JOB, P, _done, _line, _request, _retry, fixture

NOTICE = "部分批次已由本机规则兜底，请重点核对"
TERM = "输入功率不得超过680W。"


def _fail(stub: Stub, position: int, status: int) -> None:
    def inspect(raw: bytes) -> bool:
        stub.status = status if stub.attempts == position else 200
        return stub.attempts != position or status != 200

    stub.inspect = inspect


@pytest.mark.parametrize("status,outcome", [(200, "rejected"), (429, "failed"), (504, "timeout")])
def test_only_bad_physical_batch_uses_local_candidates(status: int, outcome: str) -> None:
    group = tuple(_line(i, ("* " if i == 42 else "") + TERM, "第二章") for i in range(2, 84))
    lines = (_line(1, TERM), *group, _line(84, TERM, "第三章"))
    with fixture(lines) as (client, stub, api):
        _fail(stub, 3, status)
        _retry(client)
        _done(client)
        assert NOTICE in client.get(JOB).json()["step"]
        assert stub.authenticated == 5 and len(api.committed) == 10
        assert [r[4] for r in api.committed[1::2]] == [
            "succeeded",
            "succeeded",
            outcome,
            "succeeded",
            "succeeded",
        ]
        assert [str(r[3]).split(":p")[1] for r in api.committed[::2]] == [
            "1:b1",
            "2:b1",
            "2:b2",
            "2:b3",
            "3:b1",
        ]
        for start, end in zip(api.committed[::2], api.committed[1::2], strict=True):
            assert start[4] == "started" and start[:4] == end[:4] and start[5] == end[5]
        saved = api.tx.tender.return_value.clauses
        assert tuple(item.line for item in saved) == lines
        assert [item.id for item in saved if item.fallback] == [f"d2-{i}" for i in range(42, 82)]
        assert saved[41].risk == "red" and saved[41].critical and saved[41].star
        assert all(item.confidence is None and item.source == "rule" for item in saved[41:81])
        assert all(item.risk == "amber" and item.table == "supply" for item in saved[42:81])
        assert all(item.confidence == "72.00" for item in (*saved[:41], *saved[81:]))
        assert not any(item.confirmed or item.isolated for item in saved)


def test_rejected_third_chapter_retains_manual_review_through_edits() -> None:
    lines = tuple(
        _line(i, TERM, title) for i, title in enumerate(("第一章", "第二章", "第三章", "第四章"), 1)
    )
    with fixture(lines) as (client, stub, api):
        _fail(stub, 3, 200)
        _retry(client)
        _done(client)
        assert stub.attempts == 4
        url = P + "/clause-confirmations"
        body = _request(7, mode="batch", items=["d2-3"])
        assert client.post(url, json=body).json()["accepted"] == 0
        for rev, mode in ((7, "single"), (8, "revoke")):
            edits = {"d2-3": "输入功率按原件核对。"} if rev == 7 else {}
            data = _request(rev, mode=mode, items=["d2-3"], edits=edits)
            assert client.post(url, json=data).json()["accepted"] == 1
            view = client.get(P + f"/tables?revision={rev + 1}").json()
            row = view["tables"]["supply"][2]
            assert row["fallback"] and not row["isolated"] and row["source"] == "rule"
            assert row["confirmed"] == (mode == "single") and row["confidence"] is None
            assert row["anchorId"] == "d2-3" and row["original"] == TERM
        assert api.tx.tender.return_value.clauses[2].text == "输入功率按原件核对。"


def _amend(tx: MagicMock) -> None:
    state = tx.tender.return_value
    original = replace(scan(2, (_line(1, "原技术参数。"),), ())[0], confirmed=True)
    extra = replace(state.documents[0], id=3, kind="addendum")
    tx.job.return_value = replace(tx.job.return_value, kind="tender_addendum")
    tx.project.return_value = replace(
        tx.project.return_value, states=(Stage.CONFIRMED, Stage.OPEN, *(Stage.LOCKED,) * 4)
    )
    tx.tender.return_value = replace(
        state, documents=(*state.documents, extra), clauses=(original,), status="updating"
    )


def test_addendum_fallback_never_automatically_replaces_original() -> None:
    amended = replace(_line(1, TERM), action="replace", target="1.1")
    with fixture((amended,)) as (client, stub, api):
        _amend(api.tx)
        stub.body = b"{}"
        _retry(client)
        _done(client)
        state = api.tx.tender.return_value
        assert state.status == "review_delta" and state.clauses[0].confirmed
        assert state.changes[0].action == "uncertain"
        view = client.get(P + "/tables?revision=7").json()
        after = view["changes"][0]["after"]
        assert after["fallback"] and after["anchorId"] == "d3-1" and not after["confirmed"]
        assert api.committed[-1][4] == "rejected" and stub.attempts == 1


def test_valid_empty_result_keeps_local_candidate_without_warning() -> None:
    with fixture((_line(1, TERM),)) as (client, stub, api):
        stub.content = json.dumps({"candidates": []})
        _retry(client)
        _done(client)
        row = api.tx.tender.return_value.clauses[0]
        assert row.table == "supply" and row.confidence == "80.00" and not row.confirmed
        assert NOTICE not in client.get(JOB).json()["step"] and api.committed[-1][4] == "succeeded"


@pytest.mark.parametrize(
    "failure", ["before", "after", "permission", "lease", "version", "mode", "transport"]
)
def test_unavailable_or_unverified_job_does_not_recover(failure: str) -> None:
    with fixture((_line(1, TERM), _line(2, TERM, "第二章"))) as (client, stub, api):
        tx = api.tx
        if failure in {"before", "after"}:
            fault = BusinessError(Code.BAD)
            tx.outbound.side_effect = [fault] if failure == "before" else [None, fault]

        def inspect(raw: bytes) -> bool:
            if failure == "permission":
                tx.job_owner.return_value = None
            if failure == "lease":
                tx.job.return_value = replace(tx.job.return_value, expired=True)
            if failure == "version":
                tx.project.return_value = replace(tx.project.return_value, revision=8)
            if failure == "mode":
                tx.settings.return_value = replace(
                    tx.settings.return_value, revision=2, offline=True
                )
            return False

        stub.inspect = inspect
        if failure == "transport":
            stub.status = 503
        _retry(client)
        assert not tx.save_tender.called and tx.job.return_value.status != "succeeded"
        assert stub.attempts == int(failure != "before")
        assert not any(call.args[-1] == "转本机规则" for call in tx.log.call_args_list)
