"""复用双包、证书和合同夹具，逐阶段通过正式接口准备已确认的正文。
约束字体的第二个项目独立选包，不能复用其他项目的排版证明或凭证。
"""

from tests.m1.scenarios import PROJECTS
from tests.m2.materials import FONT, MARGIN, PDF, PITCH, TOP, Upload
from tests.m2.service import Group
from tests.m2.wire import Receipt, read
from tests.m3.materials import CLOSE, OPEN
from tests.m3.projects import locked
from tests.m3.review import advance
from tests.m3.wire import SCAN, finish, select, tables, upload
from tests.m4.decisions import _advance
from tests.m4.prices import offer, save
from tests.m4.wire import fetch, recalculate
from tests.m5.materials import FIRST, TITLES, source
from tests.m5.observations import history
from tests.m5.observer import Monitor
from tests.m5.outline import _node, _save, planned
from tests.m5.prepare import Start
from tests.m5.sections import change, finalize
from tests.m5.wire import Book, book, confirm
from tests.m6.baseline import CONTRACT, TEXT, TITLE, Baseline, freeze

FONT_CLAUSE = "投标文件正文必须使用宋体"


HINT = "投标文件正文建议使用宋体"
HEADING = "标题必须使用黑体"


def advisory() -> Upload:
    """第一包仅有建议和标题要求，第二包的正文字体不得传入第一包的硬性要求。"""
    with OPEN(stream=source().body, filetype="pdf") as doc:
        for page, row, clause in (
            (2, 6, "5.8 " + HINT),
            (2, 7, "5.9 " + HEADING),
            (4, 3, "5.8 " + FONT_CLAUSE),
        ):
            doc[page].insert_text(
                (MARGIN, TOP + PITCH * row), clause, fontsize=FONT, fontname="china-s"
            )
        return Upload("optional.pdf", PDF, bytes(doc.tobytes(no_new_id=True)))


def restricted() -> Upload:
    """返回含一条明确字体要求的内存招标副本，保留包号、所有原页与范本页码。"""
    with OPEN(stream=source().body, filetype="pdf") as document:
        document[2].insert_text(
            (MARGIN, TOP + PITCH * 6), "5.8 " + FONT_CLAUSE, fontsize=FONT, fontname="china-s"
        )
        return Upload("required.pdf", PDF, bytes(document.tobytes(no_new_id=True)))


def required(group: Group, start: Start, *, hard: bool = True) -> Start:
    """在另一个项目中核实新增条款已被选中和人工确认，再复用组织内已复核材料。"""
    client = group.first
    file = restricted() if hard else advisory()
    title = "指定正文字体对照" if hard else "非强制字体对照"
    body = upload(file, title=title, deadline=CLOSE, maxBidLimitWan="488.00")
    ticket = read(client.post(PROJECTS, json=body), Receipt, 202)
    parsed = select(client, finish(client, ticket, SCAN), "1")
    actual = advance(client, parsed)
    assert actual.id != start.matched.id
    if hard:
        assert actual.one(FONT_CLAUSE).confirmed
    else:
        assert actual.one(HINT).confirmed and actual.one(HEADING).confirmed
        assert not any(FONT_CLAUSE in row.original.replace(" ", "") for row in actual.rows)
    priced = save(client, fetch(client, actual), offer())
    ready = recalculate(client, priced, materials=start.matched.materials, confirmed=True)
    return Start(_advance(group, ready), start.report, start.history)


def chapters(group: Group, monitor: Monitor, start: Start) -> tuple[Book, str, str]:
    """两个人工章节分别绑一页检测证书和三页合同，原件与章节顺序独立核验。"""
    tree = planned(group, monitor, start.matched)
    parent = next(n.id for n in tree.nodes if n.title == TITLES[-1] and not n.parent)
    report = _node(parent, TITLE, [score.anchorId for score in tree.scores])
    report.assets = [ref for ref in tree.assets if ref.id == start.report.id]
    contract = _node(parent, CONTRACT, [])
    identifier = next(ref.id for ref in tree.assets if ref.id != start.report.id and ref.page == 3)
    contract.assets = [ref for ref in tree.assets if ref.id == identifier]
    assert [ref.page for ref in report.assets + contract.assets] == [1, 1, 2, 3]
    fixed = [node.model_copy(update={"assets": []}) for node in tree.nodes]
    mapped = _save(group, tree, [*fixed, report, contract])
    assert mapped.coverage.ready
    page = book(group.peer, confirm(group, mapped, 3))
    locked(group.peer, tables(group.peer, page), 5)
    first = change(group, page, report.id, action="save", text=FIRST)
    current = change(group, first, report.id, action="save", text=TEXT, confirmed=True)
    return current, report.id, contract.id


def confirmed(group: Group, page: Book, key: str, contract: str) -> Baseline:
    """以第二名成员复读确认快照及历史版本，返回与排版无关的预期清单。"""
    final = finalize(group, page, contract)
    assert final.states[4:] == ["not_started", "locked"]
    history(group, final, key, [FIRST, TEXT])
    locked(group.peer, tables(group.peer, final), 6)
    return freeze(group, final, key)
