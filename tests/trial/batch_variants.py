"""在真实业务路由验证分批回退、无效项、补遗和人工处理。
只允许回环变体替身。按实收字节检查批量和前账，不留请求和响应。
"""

import json
from collections.abc import Callable
from unittest.mock import patch

from scripts.dev.local_stack import Stack
from tests.deepseek_batch_stub import BatchStub, batch_stub
from tests.deepseek_stub import Stub
from tests.m1.scenarios import LEDGER, RECORDS
from tests.m2.materials import pdf
from tests.m2.service import Group
from tests.m2.wire import Change, read, request
from tests.m3.materials import AMENDED_DAY, ORIGINAL_DAY, unresolved
from tests.m3.review import _issue, _one, _review, advance, blocked
from tests.m3.sources import _glyphs, _preview
from tests.m3.wire import ADDENDUM, State, route, tables, upload, wait
from tests.trial import runtime
from tests.trial.batch_cases import LIMIT, MARKS, NOTICE, SKILL, chapters
from tests.trial.controls import configure
from tests.trial.guard_cases import submit, terminal
from tests.trial.ledger import entries, inspect, paired
from tests.trial.test_configuration import PRO

type Scenario = Callable[[Stack, Group, BatchStub], None]
_SUCCESS = ("succeeded",) * 4


def weight(fact: object) -> int:
    """按外层 JSON 转义后的 UTF-8 字节计量单项，含保守的引号和分隔预算。"""
    compact = json.dumps(fact, ensure_ascii=False, separators=(",", ":"))
    return len(json.dumps(compact, ensure_ascii=False).encode("utf-8")) + 1


def exercise(stack: Stack, variants: tuple[str, ...], scenario: Scenario) -> None:
    """沿用隔离实栈与公网阻断。替换的只有回环模型响应生成器。"""

    def start(group: Group, stub: Stub) -> None:
        assert isinstance(stub, BatchStub)
        configure(group, stub)
        observe = inspect(stack, group, stub)
        checked = 0

        def verify(raw: bytes) -> bool:
            nonlocal checked
            assert observe(raw) and len(raw) <= 128 * 1024
            data = json.loads(json.loads(raw)["messages"][1]["content"])["data"]
            facts = data["facts"]
            assert 1 <= len(facts) <= LIMIT
            assert sum(weight(f) for f in facts) <= 104 * 1024
            checked += 1
            return True

        stub.inspect = verify
        scenario(stack, group, stub)
        assert checked == stub.attempts and stub.identity == [True] * checked
        assert stub.requests == [(SKILL, PRO)] * checked
        print("逐次实收与请求头核对", checked, flush=True)

    with patch.object(runtime, "deepseek_stub", return_value=batch_stub(variants)):
        runtime.exercise(stack, start)


def verify_rows(state: State, failed: set[int]) -> None:
    """按预标页与正文验证。所有回退行必须可回看且不能批量通过。"""
    assert state.status == "ready" and state.package == "1"
    assert not any("第二包特有" in r.original for r in state.rows)
    for page, marker in enumerate(MARKS, 1):
        row = state.one(marker + "说明")
        assert row.page == page and row.bbox and not row.isolated
        assert row.fallback is (page in failed) and not row.confirmed
        if row.fallback:
            assert row.source == "rule" and row.confidence is None and row.risk == "amber"
    for row in state.rows:
        if row.fallback:
            assert row.source == "rule" and row.confidence is None and row.manual
            assert row.risk == ("red" if row.critical or row.star else "amber")
    red = state.one("未附接地")
    assert red.critical and red.risk == "red" and red.manual


def _run(stack: Stack, group: Group, stub: BatchStub, outcomes: tuple[str, ...]) -> State:
    start = stub.attempts
    ticket = submit(group.first, chapters())
    job = terminal(group.first, ticket)
    assert job.status == "succeeded" and job.progress == 100
    rows = paired(stack, group, stub)
    assert tuple(r.status for r in rows[2 * start + 1 :: 2]) == outcomes
    assert stub.sizes[start:] == [1, 1, 2, 1]
    failed = {i for i, result in enumerate(outcomes, 1) if result != "succeeded"}
    assert (NOTICE in job.step) == bool(failed)
    if failed:
        assert job.step.endswith(" " + NOTICE) and job.step.count(NOTICE) == 1
    state = tables(group.first, ticket)
    assert tables(group.peer, ticket) == state
    verify_rows(state, failed)
    return state


def variants(stack: Stack, group: Group, stub: BatchStub) -> None:
    """兼容编码与单项剔除后仍保留真实候选。非空全坏和合法空数组分别结账。"""
    good = _run(stack, group, stub, _SUCCESS)
    for marker, score in zip(MARKS, ("72.00", "72.00", "62.00", "72.00"), strict=True):
        row = good.one(marker + "说明")
        assert row.source == "ai" and row.confidence == score and row.manual
    stub.content = json.dumps({"candidates": []})
    empty = _run(stack, group, stub, _SUCCESS)
    assert not any(r.fallback for r in empty.rows)
    assert all(empty.one(m + "说明").source == "rule" for m in MARKS)
    stub.content = json.dumps({"candidates": [{"ref": "outside"}]})
    bad = _run(stack, group, stub, ("rejected",) * 4)
    assert all(bad.one(m + "说明").manual for m in MARKS)
    stub.content = None


def _correct(group: Group, state: State) -> State:
    client = group.first
    row = state.one("接地说明")
    assert row.fallback
    payload = request(state.revision, mode="batch", items=[row.id])
    assert _review(client, state, payload, 0, 1) == state
    blocked(client, state)
    image = _preview(client, state, row, "内部管理员")
    _glyphs(chapters(), image, 3, "接地说明", row)
    correction = "技术参数须附接地说明及核验依据。"
    body = request(state.revision, mode="single", items=[row.id], edits={row.id: correction})
    saved = _review(client, state, body, 1, 0)
    confirmed = row.model_copy(update={"text": correction, "confirmed": True})
    assert tables(group.peer, saved).one("接地说明") == confirmed
    revoked = _one(client, saved, row.id, revoke=True)
    assert revoked.one("接地说明") == confirmed.model_copy(update={"confirmed": False})
    blocked(client, revoked)
    return advance(client, revoked)


def _addendum(stack: Stack, group: Group, stub: BatchStub, state: State, *, replace: bool) -> State:
    """补遗按其原任务和原件核账，不能冒用选包的 job_type。"""
    client = group.first
    prior = state.one(AMENDED_DAY) if replace else None
    before = entries(stack, group) if replace else paired(stack, group, stub)
    date = ORIGINAL_DAY if replace else AMENDED_DAY
    doc = pdf("amend", ("第一章 招标公告", "交货期调整为" + date)) if replace else unresolved()
    ticket, pending = _issue(client, state, upload(doc, state.revision))
    job = wait(client, ticket, ADDENDUM)
    assert job.step == "补遗范围待核对 " + NOTICE
    assert pending.status == "review_delta" and pending.rows == state.rows
    blocked(client, pending)
    assert len(pending.changes) == 1
    [delta] = pending.changes
    item = delta.after
    assert delta.action == "uncertain" and item and item.fallback and item.manual
    assert (
        item.source == "rule" and item.confidence is None and date in item.original.replace(" ", "")
    )
    rows = entries(stack, group)
    assert rows[:-2] == before and len(rows) == 2 * stub.attempts
    a, b = rows[-2:]
    assert a.status == "started" and b.status == "rejected" and a.id < b.id
    assert a.request == b.request and a.request not in {r.request for r in before}
    assert a.segment == b.segment and f":s1:j{ticket.job}:l" in a.segment
    assert a.source == b.source and a.source and a.engine == b.engine
    for entry in (a, b):
        assert entry.redacted and entry.project == ticket.id and entry.stage == 1
        assert entry.document == item.document and entry.revision == ticket.revision
        assert (entry.skill, entry.model) == stub.requests[-1]
    assert all(r.confirmed for r in pending.rows)
    form = request(pending.revision, anchorId=item.id, action="add")
    if prior:
        form = request(pending.revision, anchorId=item.id, action="replace", target=prior.id)
    ack = read(client.post(route(pending, "addendum-resolutions"), json=form), Change)
    return _effective(stack, group, tables(client, ack), item.anchorId, date)


def _effective(stack: Stack, group: Group, resolved: State, anchor: str, date: str) -> State:
    rows = entries(stack, group)
    query = {"kind": "outbound", "days": "30"}
    public = LEDGER.validate_json(group.peer.get(RECORDS, params=query).content)
    assert [(r.id, r.action, r.model, r.result) for r in public] == [
        (r.id, r.skill, r.model, r.status) for r in reversed(rows)
    ]
    assert group.other.get(RECORDS, params=query).json() == []
    active = resolved.one(date)
    if date == ORIGINAL_DAY:
        assert all(AMENDED_DAY not in r.original.replace(" ", "") for r in resolved.rows)
    assert all(r.confirmed for r in resolved.rows if r.id != active.id)
    red = resolved.one("未附接地")
    assert red.critical and red.risk == "red" and red.confirmed and red.fallback
    assert resolved.status == "ready" and active.fallback and not active.confirmed
    assert active.anchorId == anchor and active.manual
    blocked(group.first, resolved)
    finished = advance(group.first, resolved)
    assert finished.one(date).fallback
    assert entries(stack, group) == rows
    return finished


def manual(stack: Stack, group: Group, stub: BatchStub) -> None:
    """分别触发长度截断、限流、超时、末批 gzip 损坏和补遗拒收。"""
    state = _run(stack, group, stub, ("rejected", "failed", "timeout", "rejected"))
    added = _addendum(stack, group, stub, _correct(group, state), replace=False)
    _addendum(stack, group, stub, added, replace=True)
