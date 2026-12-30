"""核验人工处置证据、独立阶段确认和上游变更后的撤销。
处置均由已登录成员提交，保留原始风险并在另一个会话复读。
"""

from datetime import date
from uuid import UUID

import httpx

from apps.api.repositories.database import Unit
from tests.m2.assets import _item, _review
from tests.m2.expiry import _register
from tests.m2.history import _local, _ready
from tests.m2.materials import certificate, pdf
from tests.m2.service import Group
from tests.m2.wire import (
    ASSETS,
    HISTORY,
    LOGS,
    RECORDS,
    Asset,
    Change,
    Receipt,
    check_footer,
    denied,
    preview,
    read,
    request,
    upload,
    wait,
    write,
)
from tests.m3.projects import locked
from tests.m3.review import advance
from tests.m3.wire import ADDENDUM, Advance, State, finish, route, tables
from tests.m3.wire import upload as tender_upload
from tests.m4.evidence import REPORT
from tests.m4.prices import offer, save
from tests.m4.wire import RECALC, STAGE, Finding, Match, Outcome, fetch, project, recalculate

REASON = "等待补件终审复核"
EXPLANATION = "本轮材料仅供差异核实"
DEFER = "deferred"


def _blocked(client: httpx.Client, item: Match) -> None:
    response = client.post(route(item, STAGE), json=request(item.revision, confirmed=True))
    denied(response, 409, "MATCH_CONFLICT")
    assert fetch(client, item) == item
    locked(client, tables(client, item), 3)


def _single_audit(group: Group, key: object) -> None:
    assert isinstance(key, str)
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        records = tx.conn.execute(
            """select result from public.audit_logs
               where org_id=%s and actor_id=%s and request_id=%s""",
            (tx.actor.org, group.account.uid, UUID(key)),
        ).fetchall()
        assert records == [("成功",)]


def _act(group: Group, item: Match, row: Finding, action: str, **fields: object) -> Match:
    form = item.form(finding=row.id, action=action, confirmed=True, **fields)
    path = route(item, "decisions")
    reply = read(group.first.post(path, json=form), Outcome)
    assert (reply.id, reply.revision) == (item.id, item.revision + 1)
    assert read(group.first.post(path, json=form), Outcome) == reply
    _single_audit(group, form["requestId"])
    result = fetch(group.peer, reply)
    assert result.offer == item.offer
    if action != "added_asset":
        current = next(r for r in result.findings if r.id == row.id)
        assert current.risk == reply.risk == row.risk
        decision = next(d for d in result.decisions if d.finding == row.id)
        assert decision.action == action and decision.reason == fields.get("reason", "")
        assert decision.reviewStage == reply.reviewStage == (6 if action == DEFER else 0)
        source = decision.source.model_dump() if decision.source else None
        assert source == fields.get("source")
    return result


def _refuse(group: Group, item: Match, row: Finding) -> None:
    path = route(item, "decisions")
    for reason in ("", REASON[:-1], " " + REASON[:-1] + " "):
        form = item.form(finding=row.id, action=DEFER, confirmed=True, reason=reason)
        assert group.first.post(path, json=form).status_code == 422
    allowed = item.form(finding=row.id, action=DEFER, confirmed=True, reason=REASON)
    denied(group.other.post(path, json=allowed), 403, "FORBIDDEN")
    assert fetch(group.peer, item) == item


def _history(group: Group, item: Match) -> Match:
    bid = _ready(group, _local(group))
    page = bid.blocks[0].page
    check_footer(preview(group.first, HISTORY, bid, page), "内部管理员", page)
    source = {"kind": "history", "id": bid.id, "revision": bid.revision, "page": page}
    row = item.finding("STAR_3", "red")
    form = item.form(
        finding=row.id,
        action="referenced_history",
        confirmed=True,
        source={**source, "revision": bid.revision + 1},
    )
    assert group.first.post(route(item, "decisions"), json=form).status_code in {403, 409}
    result = _act(group, item, row, "referenced_history", source=source)
    _blocked(group.first, result)
    return result


def _advance(group: Group, item: Match) -> Match:
    for row in item.findings:
        if row.risk == "red":
            item = _act(group, item, row, DEFER, reason=REASON)
        elif row.risk == "amber":
            item = _act(group, item, row, "manual_note", reason=EXPLANATION)
    client = group.first
    body = request(item.revision, confirmed=True)
    receipt = read(client.post(route(item, STAGE), json=body), Advance)
    assert (receipt.id, receipt.revision, receipt.stage) == (item.id, item.revision + 1, 3)
    result = fetch(group.peer, receipt)
    assert result.status == "confirmed" and result.states[:2] == ["confirmed", "confirmed"]
    path = route(result, "stages/3")
    assert client.get(path).status_code == client.get(path.removeprefix("/api")).status_code == 200
    return result


def decisions(group: Group, item: Match) -> tuple[Match, Asset]:
    """验证四项人工处置、七八字边界、原风险保留、红项补证重算与人工推进。"""
    _blocked(group.first, item)
    star = item.finding("STAR_1", "red")
    assert len(REASON) == 8
    _refuse(group, item, star)
    noted = _act(group, item, star, "manual_note", reason=EXPLANATION)
    _blocked(group.first, noted)
    referenced = _history(group, noted)
    fresh = _register(group.first, date(2036, 6, 30), REPORT + "补件", "CERT-NEW")
    material = {"id": fresh.id, "purpose": "certificate", "revision": fresh.revision}
    cert = referenced.finding("CERTIFICATE", "red")
    added = _act(group, referenced, cert, "added_asset", material=material)
    green = added.finding("CERTIFICATE", "green")
    assert any((p.id, p.revision) == (fresh.id, fresh.revision) for p in green.evidence)
    assert not green.advice
    return _advance(group, added), fresh


def replace(group: Group, item: Match, asset: Asset) -> None:
    """替换已绑定的有效报告，旧预览和旧裁决均失效，原报价仍可编辑。"""
    until = date(2037, 6, 30)
    form = upload(
        certificate(until),
        REPORT + "换版",
        asset.revision,
        category="qualification",
        replaceId=asset.id,
        confirmed=True,
    )
    uploaded = write(group.first, ASSETS, form)
    wait(group.first, uploaded)
    updated = _review(
        group,
        _item(group.peer, uploaded),
        {"code": "CERT-NEW", "issuer": "样本检测中心", "expires": until.isoformat()},
    )
    assert updated.id == asset.id and updated.revision > asset.revision
    params = {"revision": asset.revision, "page": 1}
    denied(group.peer.get(f"{ASSETS}/{asset.id}/previews", params=params), 409, "STALE_VERSION")
    stale = fetch(group.first, item)
    assert stale.status == "stale" and stale.offer == item.offer
    assert not stale.findings and not stale.decisions
    assert not any(b["id"] == asset.id for b in stale.materials)
    assert stale.performanceScore == stale.deduction == "0.00"
    body = stale.form(materials=item.materials, confirmed=True)
    assert group.first.post(route(item, RECALC), json=body).status_code in {403, 409}
    assert (
        group.first.post(
            route(item, STAGE), json=request(item.revision, confirmed=True)
        ).status_code
        == 409
    )


def _resolve_limit(client: httpx.Client, prior: State, pending: State) -> State:
    # 两包均有第 2.5 条。补遗未注明包号时不得仅按相同条号自动覆盖。
    assert pending.status == "review_delta" and pending.rows == prior.rows
    assert pending.package == "1" and len(pending.changes) == 1
    change = pending.changes[0]
    assert change.action == "uncertain" and change.before is None and change.after
    assert "450万元" in change.after.original.replace(" ", "")
    locked(client, pending, 2)
    target = prior.one("488万元")
    assert target.confirmed and target.package == "1"
    form = request(pending.revision, anchorId=change.after.id, action="replace", target=target.id)
    reply = read(client.post(route(pending, "addendum-resolutions"), json=form), Change)
    assert (reply.id, reply.revision) == (pending.id, pending.revision + 1)
    updated = tables(client, reply)
    assert updated.status == "ready" and updated.package == "1"
    assert not any("488万元" in row.original.replace(" ", "") for row in updated.rows)
    assert updated.changes[0].before == target
    assert updated.changes[0].after == updated.one("450万元")
    return updated


def delta(group: Group) -> None:
    """未来日期副本补遗修改限价，旧匹配和旧确认不得越过重开的第一阶段。"""
    client = group.first
    first = project(client, "未来截止日补遗对照", future=True)
    priced = save(client, first, offer())
    priced.finding("LIMIT", "green")
    prior = tables(client, priced)
    file = pdf("change", ("第五章 供货要求", "第2.5条修改为最高投标限价450万元"))
    receipt = read(
        client.post(route(priced, "addenda"), json=tender_upload(file, priced.revision)),
        Receipt,
        202,
    )
    state = _resolve_limit(client, prior, finish(client, receipt, ADDENDUM))
    assert len(state.changes) == 1 and not state.one("450万元").confirmed
    locked(client, state, 2)
    denied(
        client.get(route(state, "matches"), params={"revision": state.revision}),
        409,
        "STAGE_CONFLICT",
    )
    ready = advance(client, state)
    stale = fetch(client, ready)
    assert stale.status == "stale" and not stale.findings and not stale.decisions
    assert stale.offer == priced.offer
    result = recalculate(client, stale)
    result.finding("LIMIT", "red")
    assert result.totals.limitWan == "450.00" and result.totals.totalWan == "462.00"
    _blocked(client, result)


def audit(group: Group) -> None:
    """验业务审计、拒绝、组织隔离与零外发，不从建议内容推断调用次数。"""
    response = group.first.get(LOGS)
    assert response.status_code == 200
    rows = RECORDS.validate_json(response.content)
    others = RECORDS.validate_json(group.other.get(LOGS).content)
    assert rows and not {r.id for r in rows}.intersection(r.id for r in others)
    assert all(r.at.tzinfo and r.alias and r.target for r in rows)
    assert any(r.result == "已拒绝" for r in rows)
    assert not any(token in response.text for token in (REASON, EXPLANATION, "PERF-006", REPORT))
    outbound = group.first.get(LOGS, params={"kind": "outbound"})
    assert outbound.status_code == 200 and outbound.json() == []
