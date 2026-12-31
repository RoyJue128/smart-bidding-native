"""同一组漏答、无效和有效行分别经适配器及选包服务回读。
只在内存中引用当批代号。记录来源、置信及账目状态，不记录载荷。
"""

import json
from collections.abc import Callable
from uuid import UUID

from apps.api.domain.errors import Code
from apps.api.domain.tenders import Line
from scripts.dev.local_stack import Stack
from tests.deepseek_batch_stub import BatchStub, batch_stub
from tests.deepseek_stub import Ledger
from tests.m2.materials import pdf
from tests.m2.service import Group
from tests.m3.wire import State, tables
from tests.trial.batch_cases import NOTICE
from tests.trial.guard_cases import submit, terminal
from tests.trial.ledger import paired

_MARKS = ("防潮说明", "低温说明", "防雷说明", "防水说明")
_LINES = tuple(
    Line(str(i), f"技术参数须有{mark}。", "第一章", f"1.{i}", 1, (0, 0, 1, 1), "1", "1")
    for i, mark in enumerate(_MARKS, 1)
)


def _answer(stub: BatchStub, empty: bool, observe: Callable[[bytes], bool] | None) -> None:
    def receive(raw: bytes) -> bool:
        assert observe is None or observe(raw)
        facts = json.loads(json.loads(raw)["messages"][1]["content"])["data"]["facts"]
        assert len(facts) == 4
        for row, token in zip(facts, _MARKS, strict=True):
            assert token in row["sentence"].replace(" ", "")
        candidates = [
            {"ref": facts[0]["ref"], "cue": facts[0]["cue"], "confidence": "61.12"},
            {"ref": facts[3]["ref"], "cue": facts[3]["cue"], "confidence": "80.00"},
            {"ref": facts[1]["ref"], "cue": facts[1]["cue"], "confidence": True},
        ]
        stub.content = json.dumps({"candidates": [] if empty else candidates})
        return True

    stub.inspect = receive


class _Proposals(Ledger):
    def fallback(self, request: UUID, batch: int, refs: tuple[str, ...], code: Code) -> None:
        raise AssertionError("成功批不得降级")


def adapter() -> None:
    """旧适配器补齐本机项。服务协议只能交付真正采用的模型项。"""
    for ledger in (Ledger, _Proposals):
        for empty in (False, True):
            _direct(ledger, empty)


def _direct(ledger: type[Ledger], empty: bool) -> None:
    with batch_stub() as stub:
        _answer(stub, empty, None)
        gate = ledger(stub)
        items = stub.client.bind(gate).extract(_LINES)
        assert stub.sizes == [4] and len(gate.started) == 1
        assert gate.finished == [(gate.started[0][0], "succeeded")]
        expected = [] if empty else [("1", "61.12"), ("4", "80.00")]
        if ledger is Ledger:
            expected = [(str(i), "61.12" if i == 1 and not empty else "80.00") for i in range(1, 5)]
        assert [(r.ref, r.confidence) for r in items] == expected
        print("直调", ledger.__name__, "空表", empty, "返回数", len(items), flush=True)


def _storage(stack: Stack, group: Group, state: State) -> None:
    with stack.admin() as conn:
        conn.execute("set transaction read only")
        actual = conn.execute(
            """select c.clause_ref,c.source_type,c.confidence
            from private.tender_snapshots s join private.tender_members m
              on (s.org_id,s.project_id,s.id)=(m.org_id,m.project_id,m.snapshot_id)
            join public.tender_clauses c
              on (m.org_id,m.project_id,m.clause_id)=(c.org_id,c.project_id,c.id)
            where s.org_id=%s and s.project_id=%s and s.revision=%s""",
            (group.account.org_id, state.id, state.revision),
        ).fetchall()
    assert len(actual) == len(state.rows)
    assert {
        (key, origin, None if score is None else format(score, ".2f"))
        for key, origin, score in actual
    } == {(r.id, r.source, r.confidence) for r in state.rows}


def service(stack: Stack, group: Group, stub: BatchStub) -> None:
    """候选未采用时应与本机技术条款一致。合法空表既不拒收也不算异常回退。"""
    source = pdf(
        "origin",
        ("标包 1", "第一章", *(r.number + " " + r.text for r in _LINES)),
        ("标包 2", "第二章", "2.1 技术参数须有第二包特有证明。"),
    )
    observe = stub.inspect
    assert observe
    results = []
    for empty in (False, True):
        _answer(stub, empty, observe)
        ticket = submit(group.first, source)
        job = terminal(group.first, ticket)
        assert job.status == "succeeded" and job.progress == 100 and NOTICE not in job.step
        state = tables(group.first, ticket)
        assert state == tables(group.peer, ticket)
        rows = [state.one(name) for name in _MARKS]
        assert all(not row.fallback and row.page == 1 and row.bbox for row in rows)
        assert len({row.anchorId for row in rows}) == 4
        _storage(stack, group, state)
        results.append([(r.source, r.confidence) for r in rows])
    logs = paired(stack, group, stub)
    assert stub.sizes == [4, 4] and [r.status for r in logs[1::2]] == ["succeeded"] * 2
    print("混合与空表实服来源", results, flush=True)
    local = ("rule", "80.00")
    assert results == [[("ai", "61.12"), local, local, ("ai", "80.00")], [local] * 4]
