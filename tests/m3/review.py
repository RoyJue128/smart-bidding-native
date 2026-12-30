"""按预标和实际状态检查批量跳过、人工校正、确认传播和变更重开。
只经公开写入接口改变状态，刷新结果和审计独立读取。
"""

import httpx

from tests.m2.service import Group
from tests.m2.wire import LOGS, RECORDS, Change, Form, Receipt, denied, read, request
from tests.m3.materials import AMENDED_DAY, CODE, ORIGINAL_DAY, TITLE, addendum, unresolved
from tests.m3.projects import locked
from tests.m3.wire import ADDENDUM, Advance, Review, State, finish, route, tables, upload

CORRECTED = "供货清单已核对，备用电池共十四套。"
REVIEW = "clause-confirmations"
ADVANCE = "stages/1/confirmations"


def _review(client: httpx.Client, state: State, payload: Form, count: int, skipped: int) -> State:
    path = route(state, REVIEW)
    reply = read(client.post(path, json=payload), Review)
    assert (reply.id, reply.revision) == (state.id, state.revision + int(count > 0))
    assert (reply.accepted, reply.skipped) == (count, skipped)
    assert read(client.post(path, json=payload), Review) == reply
    return tables(client, reply)


def batch(client: httpx.Client, state: State) -> State:
    """独立算出允许批量的 ID 集，核对实际确认集合和拒绝数，不能只看总量。"""
    candidates = [row for row in state.rows if not row.confirmed]
    assert candidates
    keys = [row.id for row in candidates]
    allowed = {row.id for row in candidates if not row.manual}
    confirmed = {row.id for row in state.rows if row.confirmed}
    payload = request(state.revision, mode="batch", items=keys)
    result = _review(client, state, payload, len(allowed), len(keys) - len(allowed))
    assert {row.id for row in result.rows if row.confirmed} == confirmed | allowed
    assert {row.id for row in result.rows} == {row.id for row in state.rows}
    return result


def _one(client: httpx.Client, state: State, key: str, *, revoke: bool = False) -> State:
    mode = "revoke" if revoke else "single"
    result = _review(client, state, request(state.revision, mode=mode, items=[key]), 1, 0)
    previous = {row.id for row in state.rows if row.confirmed}
    confirmed = {row.id for row in result.rows if row.confirmed}
    assert confirmed == (previous - {key} if revoke else previous | {key})
    return result


def blocked(client: httpx.Client, state: State) -> None:
    """未完成逐条核对或存疑的差异均不能推进，旧确认不可替代人工核对。"""
    response = client.post(route(state, ADVANCE), json=request(state.revision, confirmed=True))
    denied(response, 409, "TENDER_CONFLICT")
    assert tables(client, state) == state
    locked(client, state, 2)


def advance(client: httpx.Client, state: State) -> State:
    """逐条确认所有遗留要求，再由当前用户确认阶段一并实查阶段二准入。"""
    for row in state.rows:
        if not row.confirmed:
            assert not row.uncertain
            state = _one(client, state, row.id)
    assert all(row.confirmed for row in state.rows)
    assert state.states[0] == "in_progress"
    response = client.post(route(state, ADVANCE), json=request(state.revision, confirmed=True))
    ack = read(response, Advance)
    assert (ack.id, ack.revision, ack.stage) == (state.id, state.revision + 1, 2)
    current = tables(client, ack)
    assert current.states[0] == "confirmed"
    assert current.states[1] in {"not_started", "needs_review"}
    endpoint = route(current, "stages/2")
    assert client.get(endpoint).status_code == 200
    assert client.get(endpoint.removeprefix("/api")).status_code == 200
    return current


def corrections(group: Group, state: State) -> State:
    """校正后原文及锚点不变，跨成员刷新可见；撤销后阶段二重新受限。"""
    client = group.first
    red = state.one("165万元")
    blocked(client, state)
    item = state.one("备用电池")
    form = request(state.revision, mode="single", items=[item.id], edits={item.id: CORRECTED})
    edited = _review(client, state, form, 1, 0)
    changed = tables(group.peer, edited).one("备用电池")
    assert changed == item.model_copy(update={"text": CORRECTED, "confirmed": True})
    denied(
        client.get(route(state, "tables"), params={"revision": state.revision}),
        409,
        "STALE_VERSION",
    )
    swept = batch(client, edited)
    assert not swept.one("165万元").confirmed
    blocked(client, swept)
    accepted = advance(client, swept)
    reopened = _one(client, accepted, red.id, revoke=True)
    assert reopened.states[0] == "in_progress"
    blocked(client, reopened)
    return advance(client, reopened)


def _issue(client: httpx.Client, state: State, form: Form) -> tuple[Receipt, State]:
    endpoint = route(state, "addenda")
    receipt = read(client.post(endpoint, json=form), Receipt, 202)
    assert (receipt.id, receipt.revision) == (state.id, state.revision + 1)
    assert read(client.post(endpoint, json=form), Receipt, 202) == receipt
    return receipt, finish(client, receipt, ADDENDUM)


def revise(client: httpx.Client, state: State) -> State:
    """明确编号只换一条；相同内容换请求号仍不得重复创建任务或差异。"""
    ticket, result = _issue(client, state, upload(addendum(), state.revision))
    assert result.status == "ready" and result.states[0] == "in_progress"
    before, after = state.one(ORIGINAL_DAY), result.one(AMENDED_DAY)
    assert before.confirmed and not after.confirmed
    assert before.document != after.document and before.anchorId != after.anchorId
    assert len(result.changes) == 1
    change = result.changes[0]
    assert change.action == "replace" and change.before == before and change.after == after
    assert {r.id: r for r in state.rows if r.id != before.id} == {
        r.id: r for r in result.rows if r.id != after.id
    }
    assert result.one("备用电池").text == CORRECTED
    again = client.post(route(state, "addenda"), json=upload(addendum(), result.revision))
    assert read(again, Receipt, 202) == ticket
    assert tables(client, result) == result
    locked(client, result, 2)
    return result


def ambiguous(client: httpx.Client, state: State) -> None:
    """无明确目标的补遗保留原版和确认，人工指定映射后仅重开该条。"""
    _, pending = _issue(client, state, upload(unresolved(), state.revision))
    assert pending.status == "review_delta" and pending.rows == state.rows
    blocked(client, pending)
    unknown = [delta for delta in pending.changes if delta.action == "uncertain"]
    assert len(unknown) == len(pending.changes) == 1 and unknown[0].after is not None
    assert AMENDED_DAY in unknown[0].after.original.replace(" ", "")
    target = state.one(ORIGINAL_DAY)
    form = request(
        pending.revision, anchorId=unknown[0].after.id, action="replace", target=target.id
    )
    receipt = read(client.post(route(pending, "addendum-resolutions"), json=form), Change)
    assert (receipt.id, receipt.revision) == (state.id, pending.revision + 1)
    result = tables(client, receipt)
    assert result.status == "ready" and not result.one(AMENDED_DAY).confirmed
    assert all(ORIGINAL_DAY not in row.original for row in result.rows)
    advance(client, result)


def audit(group: Group) -> None:
    """从两组织分别读取业务审计和外发记录，原文、校正文本和身份不得进入日志。"""
    response = group.first.get(LOGS)
    assert response.status_code == 200
    events = RECORDS.validate_json(response.content)
    assert events and all(e.alias and e.target and e.at.tzinfo for e in events)
    assert any(e.result == "已拒绝" for e in events)
    assert all(value not in response.text for value in (TITLE, CODE, CORRECTED, ORIGINAL_DAY))
    others = RECORDS.validate_json(group.other.get(LOGS).content)
    assert not {e.id for e in events}.intersection(e.id for e in others)
    outbound = group.first.get(LOGS, params={"kind": "outbound"})
    assert outbound.status_code == 200 and outbound.json() == []
