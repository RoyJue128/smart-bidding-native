"""验证 M1 空项目补传及 M3 带文件新建、选包前置和组织隔离。
经公开 API 验收行为，经临时成员的真实事务独立核对快照。
"""

from decimal import Decimal
from uuid import uuid4

import httpx

from apps.api.domain.tenders import Tenders
from tests.m1.scenarios import JOBS, PROJECTS
from tests.m2.service import Group
from tests.m2.wire import Receipt, denied, read, request
from tests.m3.materials import CLOSE, CODE, TITLE, packages, word
from tests.m3.observations import FIRST, SECOND, observe
from tests.m3.wire import (
    CHOOSE,
    LOCKED,
    SCAN,
    State,
    finish,
    route,
    select,
    tables,
    upload,
    wait,
)


def locked(client: httpx.Client, state: State, stage: int) -> None:
    """项目 UI 调用的 API、直达页面与助手都应先拦截未开放阶段。"""
    endpoint = route(state, f"stages/{stage}")
    form = request(state.revision, stage=stage, skill="tender-clause-extract")
    for reply in (
        client.get(endpoint),
        client.get(endpoint.removeprefix("/api")),
        client.post(route(state, "assistant-requests"), json=form),
    ):
        denied(reply, 409, "STAGE_CONFLICT")


def _invalid_selection(client: httpx.Client, state: State, choice: str) -> None:
    response = client.post(route(state, "packages"), json=request(state.revision, package=choice))
    denied(response, 409, "TENDER_CONFLICT")
    assert tables(client, state) == state


def empty_project(group: Group) -> State:
    """空项目不可越过拆解，补传后必须在同一项目选包，单包也不可自动选择。"""
    client = group.first
    form = {"title": "后补招标文件", "requestId": str(uuid4()), "deadline": CLOSE}
    receipt = read(client.post(PROJECTS, json=form), Receipt, 202)
    wait(client, receipt, "project_init")
    state = tables(client, receipt)
    assert state.status == "empty" and state.states == LOCKED and not state.rows
    _invalid_selection(client, state, "all")
    locked(client, state, 1)
    path = route(state, "tender-documents")
    body = upload(word(), state.revision, maxBidLimitWan="999999999999.99")
    job = read(client.post(path, json=body), Receipt, 202)
    assert job.id == state.id and job.revision == state.revision + 1
    assert read(client.post(path, json=body), Receipt, 202) == job
    pending = finish(client, job, SCAN)
    assert pending.maxBidLimitWan == "999999999999.99"
    assert [(item.ref, item.name) for item in pending.packages] == [("all", "整本")]
    return select(client, pending, "all")


def _limits(client: httpx.Client) -> None:
    form = upload(packages(), title=TITLE)
    for amount in ("0", "-1", "165.001", "1000000000000", 165):
        response = client.post(PROJECTS, json={**form, "maxBidLimitWan": amount})
        denied(response, 422, "INVALID_REQUEST")
    assert client.get(PROJECTS, params={"keyword": TITLE}).json() == []


def _check_batch(group: Group, pending: State) -> None:
    assert pending.status == CHOOSE and pending.states == LOCKED
    assert {p.ref for p in pending.packages} == {"1", "2"}
    assert pending.tenderCode == CODE and pending.maxBidLimitWan == "165.00"
    assert not pending.package and not pending.rows and not pending.changes
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Tenders)
        snapshot = tx.tender(pending.id)
        assert snapshot and not snapshot.clauses and not snapshot.package
        assert snapshot.revision == pending.revision and len(snapshot.documents) == 1
        assert snapshot.documents[0].pages == 4
    observe(group, pending, FIRST)
    locked(group.first, pending, 1)
    _invalid_selection(group.first, pending, "3")


def _isolation(group: Group, state: State) -> None:
    assert tables(group.peer, state) == state
    assert state.job is not None
    for path in (route(state, "tables"), route(state, "previews")):
        params: dict[str, int | str] = {"revision": state.revision}
        if path.endswith("/previews"):
            params["anchorId"] = state.rows[0].anchorId
        denied(group.other.get(path, params=params), 403, "FORBIDDEN")
    denied(group.other.get(f"{JOBS}/{state.job}"), 403, "FORBIDDEN")
    form = request(state.revision, mode="single", items=[state.rows[0].id])
    denied(group.other.post(route(state, "clause-confirmations"), json=form), 403, "FORBIDDEN")
    assert tables(group.first, state) == state


def _six_tables(state: State) -> None:
    assert all(state.tables.groups().values())
    assert all(row.source == "rule" for row in state.rows)
    assert all(row.chapter and row.original and not row.confirmed for row in state.rows)
    assert all(row.page in {1, 2, 4} for row in state.rows)
    assert all(row.page == 2 and row.template for row in state.tables.templates)
    assert any("投标函" in row.template for row in state.tables.templates)
    assert not any("488" in row.text or "700" in row.original for row in state.rows)
    assert state.one("120日").package == ""
    red = state.one("165万元")
    assert red.package == "2" and red.star and red.risk == "red" and red.critical
    assert red in state.tables.redlines and red.source == "rule"
    assert state.one("备用电池") in state.tables.supply
    assert state.maxBidLimitWan and Decimal(state.maxBidLimitWan) == Decimal("165.00")


def two_packages(group: Group) -> State:
    """同一建项请求仅生成一次，人工选择第二包后只看公共与目标范围。"""
    client = group.first
    _limits(client)
    form = upload(packages(), title=TITLE, tenderCode=CODE, deadline=CLOSE, maxBidLimitWan="165.00")
    result = read(client.post(PROJECTS, json=form), Receipt, 202)
    assert read(client.post(PROJECTS, json=form), Receipt, 202) == result
    assert result.revision == 1
    assert len(client.get(PROJECTS, params={"keyword": TITLE}).json()) == 1
    pending = finish(client, result, SCAN)
    _check_batch(group, pending)
    state = select(client, pending, "2")
    observe(group, state, SECOND)
    _six_tables(state)
    _isolation(group, state)
    _invalid_selection(client, state, "1")
    locked(client, state, 2)
    return state
