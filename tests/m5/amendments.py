"""以相互独立的全新临时项目区分已确认后的实质修改和初次编写。
不借用已回退项目的标黄状态，所有改动均走正式保存与同组织复读。
"""

from tests.m2.service import Group
from tests.m2.wire import read, request
from tests.m3.projects import locked
from tests.m3.wire import route, tables
from tests.m4.decisions import _advance
from tests.m4.prices import offer, save
from tests.m4.wire import recalculate
from tests.m5.materials import FIRST, SECOND, TITLES
from tests.m5.observations import history, recorded
from tests.m5.observer import Monitor
from tests.m5.outline import TARGET, _node, _save, planned
from tests.m5.prepare import Start, _project
from tests.m5.sections import PLACEHOLDER, change, draft, finalize
from tests.m5.wire import Book, Page, Saved, book, confirm, outline, versions


def _ready(group: Group, monitor: Monitor, start: Start, title: str) -> tuple[Book, str]:
    priced = save(group.first, _project(group, title), offer())
    result = recalculate(group.first, priced, materials=start.matched.materials, confirmed=True)
    ready = planned(group, monitor, _advance(group, result))
    assert ready.states[2:] == ["in_progress", "locked", "locked", "locked"]
    parent = next(n.id for n in ready.nodes if n.title == TITLES[-1] and not n.parent)
    node = _node(parent, TARGET, [s.anchorId for s in ready.scores])
    node.assets = [ready.assets[0]]
    saved = _save(group, ready, [*ready.nodes, node])
    assert saved.coverage.ready and saved.states == ready.states
    page = book(group.peer, confirm(group, saved, 3))
    assert page.states == ["confirmed"] * 3 + ["not_started", "locked", "locked"]
    return page, node.id


def _checked(group: Group, page: Page, number: int) -> None:
    expected = ["confirmed"] * (number - 1) + ["in_progress"] + ["needs_review"] * (6 - number)
    assert page.states == expected
    with group.db.begin(group.peer_uid) as unit:
        actual = unit.project(page.id)
        assert actual.revision == page.revision and list(actual.states) == expected
    state = tables(group.peer, page)
    for stage in range(number + 1, 7):
        locked(group.first, state, stage)


def amendments(group: Group, monitor: Monitor, start: Start) -> None:
    """首写不标黄。分别重命名已确认子章和改写已确认正文，下游须全部待复核且不可越级。"""
    page, key = _ready(group, monitor, start, "目录确认后改名对照")
    tree = outline(group.first, page)
    unchanged = _save(group, tree, tree.nodes)
    assert unchanged.states == tree.states and unchanged.status == "confirmed"
    assert book(group.peer, unchanged).sections == page.sections
    nodes = [node.model_copy(deep=True) for node in unchanged.nodes]
    row = next(n for n in nodes if n.id == key)
    row.title = "人工复核后的章节标题"
    renamed = _save(group, unchanged, nodes)
    assert renamed.coverage.ready and renamed.revision == unchanged.revision + 1
    _checked(group, renamed, 3)

    original, second = _ready(group, monitor, start, "正文确认后手改对照")
    assert original.id != page.id
    initial = change(group, original, second, action="save", text=FIRST)
    assert initial.states[3:] == ["in_progress", "locked", "locked"]
    before = finalize(group, initial, second)
    assert before.states == ["confirmed"] * 4 + ["not_started", "locked"]
    assert before.one(second).human == SECOND
    saved = change(group, before, second, action="save", text=FIRST, confirmed=True)
    _checked(group, saved, 4)
    history(group, saved, second, [FIRST, SECOND + PLACEHOLDER, SECOND, FIRST])
    _identical(group, monitor, start)


def _identical(group: Group, monitor: Monitor, start: Start) -> None:
    # 已确认时先观察重复确认、轮询及独立建议，再显式另存正文并重放同一请求。
    original, key = _ready(group, monitor, start, "同文另存与未采纳建议")
    before = finalize(group, original, key)
    repeated = change(group, before, key, "confirmations", confirmed=True)
    assert repeated.states == before.states and repeated.one(key) == before.one(key)
    proposed = draft(group, monitor, repeated, key)
    assert proposed.states == before.states and proposed.one(key).confirmed
    assert book(group.peer, proposed) == proposed
    assert versions(group.peer, proposed, key) == versions(group.first, proposed, key)
    prior = versions(group.peer, proposed, key)
    assert prior[-1].text == SECOND and len(prior) == 2
    url = route(proposed, f"sections/{key}")
    form = request(
        proposed.revision, version=prior[-1].version, action="save", text=SECOND, confirmed=True
    )
    ack = read(group.first.put(url, json=form), Saved)
    assert ack.version == prior[-1].version + 1 and ack.revision == proposed.revision + 1
    current = book(group.peer, ack)
    assert current.one(key).human == SECOND and not current.one(key).confirmed
    _checked(group, current, 4)
    assert read(group.first.put(url, json=form), Saved) == ack
    assert book(group.peer, ack) == current
    assert versions(group.peer, current, key)[:-1] == prior
    history(group, current, key, [SECOND + PLACEHOLDER, SECOND, SECOND])
    recorded(group, form, "保存正文")
