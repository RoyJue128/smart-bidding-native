"""沿用 M4 实库的投标文件、评审、报价和资料复核链建立阶段三起点。
仅临时合成成员、双包内存文件与脱敏样本，全部通过原业务接口推进。
"""

from dataclasses import dataclass
from datetime import date

from tests.m1.scenarios import PROJECTS
from tests.m2.expiry import _register
from tests.m2.history import _local, _ready
from tests.m2.service import Group
from tests.m2.wire import ASSETS, Asset, Bid, Receipt, check_footer, denied, preview, read, request
from tests.m3.materials import CLOSE
from tests.m3.projects import locked
from tests.m3.review import advance
from tests.m3.sources import _glyphs, _preview
from tests.m3.wire import SCAN, State, finish, route, select, tables, upload
from tests.m4.decisions import _advance
from tests.m4.evidence import REPORT, register
from tests.m4.prices import offer, save, verify_totals
from tests.m4.wire import Match, fetch, recalculate
from tests.m5.materials import OTHER, TITLES, source
from tests.m5.wire import OUTLINE, PLAN, SECTIONS, outline


@dataclass(frozen=True, repr=False)
class Start:
    matched: Match
    report: Asset
    history: Bid


def _legal(group: Group, parsed: State) -> None:
    assert parsed.package == "1" and len(parsed.tables.scoring) >= 2
    assert all(OTHER not in r.original and "165万元" not in r.original for r in parsed.rows)
    assert parsed.one("两个月").chapter == "第四章"
    assert parsed.one("三个月").chapter == "第五章"
    formats = {r.template: r for r in parsed.tables.templates}
    assert set(TITLES) <= formats.keys()
    first = formats["投标函"]
    assert first.page == 4 and "单位" in first.fields
    checked = _preview(group.first, parsed, first, "内部管理员")
    _glyphs(source(), checked, 4, "投标函", first)
    query: dict[str, int | str] = {"revision": parsed.revision, "anchorId": first.anchorId}
    denied(group.other.get(route(parsed, "previews"), params=query), 403, "FORBIDDEN")


def _project(group: Group, title: str = "目录与章节联调") -> Match:
    form = upload(source(), title=title, deadline=CLOSE, maxBidLimitWan="488.00")
    client = group.first
    receipt = read(client.post(PROJECTS, json=form), Receipt, 202)
    parsed = select(client, finish(client, receipt, SCAN), "1")
    _legal(group, parsed)
    state = advance(client, parsed)
    locked(client, state, 3)
    query = {"revision": state.revision}
    denied(client.get(route(state, OUTLINE), params=query), 409, "STAGE_CONFLICT")
    denied(client.post(route(state, PLAN), json=request(state.revision)), 409, "STAGE_CONFLICT")
    return fetch(client, state)


def prepare(group: Group) -> Start:
    """生成阶段二已确认的实库项目，纳入有效证书、齐页合同和已清洗历史对照。"""
    item = _project(group)
    priced = save(group.first, item, offer())
    verify_totals(priced)
    proof = register(group)
    valid = _register(group.first, date(2036, 6, 30), REPORT + "有效件", "CERT-MAIN")
    contracts = {a.id for a in proof.contracts.values() if not a.missing}
    bindings = [row for row in proof.bindings if row["id"] in contracts]
    assert bindings and all(row["purpose"] == "contract" for row in bindings)
    bindings.append({"id": valid.id, "revision": valid.revision, "purpose": "certificate"})
    ready = recalculate(group.first, priced, materials=bindings, confirmed=True)
    row = ready.finding("CERTIFICATE", "green")
    assert any((p.id, p.revision, p.page) == (valid.id, valid.revision, 1) for p in row.evidence)
    check_footer(preview(group.first, ASSETS, valid, 1), "内部管理员", 1)
    current = _advance(group, ready)
    locked(group.first, tables(group.first, current), 4)
    result = outline(group.peer, current)
    assert result.status == "empty" and result.job is None and not result.nodes
    assert not result.coverage.ready and result.coverage.mandatoryMissing
    for path in (OUTLINE, SECTIONS):
        query = {"revision": current.revision}
        denied(group.other.get(route(current, path), params=query), 403, "FORBIDDEN")
    denied(group.other.post(route(current, PLAN), json=request(current.revision)), 403, "FORBIDDEN")
    return Start(current, valid, _ready(group, _local(group)))
