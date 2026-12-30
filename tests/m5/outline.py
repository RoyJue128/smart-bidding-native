"""核对规划任务、刚性目录、评分去重与人工解锁。
按已确认招标的原始锚点和实库版本独立比较，不以页面百分比作为唯一依据。
"""

from datetime import date
from uuid import uuid4

from tests.m2.expiry import _register
from tests.m2.service import Group
from tests.m2.wire import Change, Receipt, denied, read, request
from tests.m3.projects import locked
from tests.m3.wire import route, tables, wait
from tests.m4.wire import Source
from tests.m5.materials import TITLES
from tests.m5.observations import lease, published, recorded, stored
from tests.m5.observer import TIMEOUT, Monitor
from tests.m5.wire import (
    CONFLICT,
    OUTLINE,
    PLAN,
    SECTIONS,
    STALE,
    Book,
    Mapped,
    Node,
    Outline,
    book,
    confirm,
    outline,
)

TARGET = "本轮页面人工章节"
PLAN_JOB = "outline_plan"


def planned(group: Group, monitor: Monitor, prior: Change) -> Outline:
    """在规划中分别读取空白页面和保留骨架的实库，成功后核对法定标题与锚点。"""
    with monitor.pause(PLAN_JOB):
        form = request(prior.revision)
        ticket = read(group.first.post(route(prior, PLAN), json=form), Receipt, 202)
        assert (ticket.id, ticket.revision) == (prior.id, prior.revision + 1)
        assert monitor.started.wait(TIMEOUT)
        visible = outline(group.peer, ticket)
        assert (visible.status, visible.job, visible.nodes) == ("processing", ticket.job, [])
        query = {"revision": ticket.revision}
        denied(group.first.get(route(ticket, SECTIONS), params=query), 409, "STAGE_CONFLICT")
        pending = lease(group, ticket, PLAN_JOB)
        assert tuple(n.title for n in pending.nodes if not n.parent) == TITLES
        assert all(n.mandatory and n.anchor for n in pending.nodes if not n.parent)
    wait(group.first, ticket, PLAN_JOB)
    done = published(group, ticket, pending)
    current = outline(group.peer, ticket)
    assert current.status == "ready" and [n.id for n in current.nodes] == [n.id for n in done.nodes]
    parsed = tables(group.peer, current)
    anchors = {r.template: r.anchorId for r in parsed.tables.templates}
    for node in current.nodes:
        if not node.parent:
            assert node.anchor == anchors[node.title] and node.id == "r-" + node.anchor
    keys = {r.anchorId for r in parsed.tables.scoring if r.confirmed}
    assert len(current.scores) >= 2 and {s.anchorId for s in current.scores} <= keys
    assert current.assets and all(a.kind == "asset" for a in current.assets)
    assert all(a in current.assets for node in current.nodes for a in node.assets)
    return current


def _node(parent: str, title: str, scores: list[str]) -> Node:
    return Node(
        id="u-" + uuid4().hex,
        parent=parent,
        title=title,
        scores=scores,
        assets=[],
        anchor="",
        mode="text",
        mandatory=False,
    )


def _save(group: Group, item: Outline, nodes: list[Node], *, delete: bool = False) -> Outline:
    form = request(item.revision, nodes=[n.model_dump() for n in nodes], confirmed=delete)
    url = route(item, OUTLINE)
    receipt = read(group.first.put(url, json=form), Mapped)
    assert (receipt.id, receipt.revision) == (item.id, item.revision + 1)
    recorded(group, form, "保存投标大纲")
    after = outline(group.peer, receipt)
    assert after.nodes == nodes and receipt.coverage == after.coverage
    assert stored(group, after).nodes
    return after


def _reject(group: Group, item: Outline, nodes: list[Node], confirmed: bool = True) -> None:
    form = request(item.revision, nodes=[n.model_dump() for n in nodes], confirmed=confirmed)
    response = group.first.put(route(item, OUTLINE), json=form)
    assert response.status_code in {403, 409, 422}
    assert outline(group.peer, item) == item


def _blocked(group: Group, item: Outline) -> None:
    assert not item.coverage.ready
    path = route(item, "stages/3/confirmations")
    denied(group.first.post(path, json=request(item.revision, confirmed=True)), 409, CONFLICT)
    locked(group.peer, tables(group.peer, item), 4)


def _protected(group: Group, item: Outline) -> None:
    root = next(n for n in item.nodes if not n.parent)
    _reject(group, item, [n for n in item.nodes if n != root])
    _reject(
        group,
        item,
        [n if n != root else n.model_copy(update={"title": "另造一级"}) for n in item.nodes],
    )
    parent = next(n.id for n in item.nodes if n.title == TITLES[-1] and not n.parent)
    assert next(n for n in reversed(item.nodes) if not n.parent).id == parent
    target = _node(parent, "未核实证据", [])
    other = _register(group.other, date(2036, 6, 30), "其他组织复核材料", "CERT-OTHER")
    foreign = Source(kind="asset", id=other.id, revision=other.revision, page=1)
    assert foreign not in item.assets
    _reject(group, item, [*item.nodes, target.model_copy(update={"assets": [foreign]})])
    stale = item.assets[0].model_copy(update={"revision": item.assets[0].revision + 1})
    _reject(group, item, [*item.nodes, target.model_copy(update={"assets": [stale]})])
    _reject(group, item, [*item.nodes, target.model_copy(update={"scores": ["d2-999"]})])
    body = request(item.revision, nodes=[n.model_dump() for n in item.nodes], confirmed=True)
    denied(group.other.put(route(item, OUTLINE), json=body), 403, "FORBIDDEN")


def _missing(group: Group, item: Outline, parent: str) -> Outline:
    anchors = [score.anchorId for score in item.scores]
    missing = anchors[-1]
    retained = [n.model_copy(update={"scores": []}) if n.scores else n for n in item.nodes]
    first = _node(parent, TARGET, anchors[:-1])
    first.assets = [item.assets[0]]
    duplicate = _node(first.id, "重复评分对照", anchors[:1])
    position = next(i for i, n in enumerate(retained) if n.id == parent) + 1
    retained[position:position] = [first, duplicate]
    result = _save(group, item, retained)
    coverage = result.coverage
    assert coverage.missing == [missing] and coverage.total == len(anchors)
    assert coverage.covered == len(anchors) - 1 and coverage.percent != "100.00"
    _blocked(group, result)
    stale = request(item.revision, nodes=[n.model_dump() for n in retained], confirmed=True)
    denied(group.peer.put(route(item, OUTLINE), json=stale), 409, STALE)
    nodes = [n for n in retained if n.id != duplicate.id]
    _reject(group, result, nodes, confirmed=False)
    return _save(group, result, nodes, delete=True)


def complete(group: Group, item: Outline) -> Book:
    """漏映射、重复、空标题、未确认删章和旧版均不得跨阶段，完整覆盖后人工推进。"""
    _protected(group, item)
    parent = next(n.id for n in item.nodes if n.title == TITLES[-1] and not n.parent)
    partial = _missing(group, item, parent)
    nodes = [n.model_copy(deep=True) for n in partial.nodes]
    target = next(n for n in nodes if n.title == TARGET)
    target.scores = [s.anchorId for s in partial.scores]
    target.title = ""
    empty = _save(group, partial, nodes)
    assert empty.coverage.percent == "100.00" and target.id in empty.coverage.emptyTitles
    _blocked(group, empty)
    target.title = TARGET
    full = _save(group, empty, nodes)
    assert full.coverage.ready and not full.coverage.missing and not full.coverage.emptyTitles
    ack = confirm(group, full, 3)
    result = book(group.peer, ack)
    assert result.states[:3] == ["confirmed"] * 3 and result.one(target.id).assets == target.assets
    locked(group.peer, tables(group.peer, result), 5)
    return result
