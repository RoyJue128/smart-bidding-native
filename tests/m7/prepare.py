"""用双包原件和已复核材料走完阶段一到五，保留每次正式确认前的独立预期。
第二次排版必须来自新正文及新证明，不能借用旧终审豁免。
"""

from dataclasses import dataclass

from tests.m1.scenarios import PROJECTS
from tests.m2.materials import FONT, MARGIN, PDF, PITCH, TOP, Upload, _page
from tests.m2.service import Group
from tests.m2.wire import Receipt, denied, read, request
from tests.m3.materials import CLOSE, OPEN
from tests.m3.projects import locked
from tests.m3.review import advance
from tests.m3.wire import SCAN, finish, route, select, tables, upload
from tests.m4.decisions import _advance
from tests.m4.prices import offer, save, verify_totals
from tests.m4.wire import fetch, recalculate
from tests.m5.materials import source
from tests.m5.prepare import Start
from tests.m5.sections import change
from tests.m5.wire import book, confirm
from tests.m6.access import DEFAULT
from tests.m6.access import advance as confirm_layout
from tests.m6.baseline import Baseline, freeze, verified
from tests.m6.jobs import stored
from tests.m6.prepare import chapters, confirmed
from tests.m6.wire import View, done, submit, view
from tests.m7.probe import Probe
from tests.m7.samples import tender
from tests.m7.wire import EXPORTS, REVIEWS, Page

PRIMARY = "目录与章节联调"
SECONDARY = "联调单一格式对照"
PURCHASER = "合成北区采购中心"
OTHER_BUYER = "合成西区采购中心"
STOPPED = "联调中止对照"


@dataclass(frozen=True, repr=False)
class Case:
    base: Baseline
    section: str
    current: View


def _labeled(buyer: str, clean: bool) -> Upload:
    with OPEN(stream=(source() if clean else tender()).body, filetype="pdf") as doc:
        if clean:
            doc.delete_page(1)
            _page(doc, ("标包 1", "第五章 供货要求", "2.5 ★最高投标限价488万元"))
            doc.move_page(len(doc) - 1, 1)
        text = "5.8 公告日期：2026-01-01；招标人：" + buyer
        # 日期和主体同一行，按可用宽度约束字号，避免裁掉右侧的确认依据。
        size = min(FONT, int((doc[2].rect.width - 2 * MARGIN) // len(text)))
        doc[2].insert_text((MARGIN, TOP + PITCH * 6), text, fontsize=size, fontname="china-s")
        assert text.replace(" ", "") in doc[2].get_text().replace(" ", "")
        return Upload("controlled.pdf", PDF, bytes(doc.tobytes(no_new_id=True)))


def project(
    group: Group, inputs: Start, title: str, buyer: str = PURCHASER, *, clean: bool = False
) -> Start:
    """新建另一项目，独立确认包与招标人条款，仅复用同组织有效材料。"""
    client = group.first
    data = upload(_labeled(buyer, clean), title=title, deadline=CLOSE, maxBidLimitWan="488.00")
    ticket = read(client.post(PROJECTS, json=data), Receipt, 202)
    chosen = select(client, finish(client, ticket, SCAN), "1")
    state = advance(client, chosen)
    assert state.one(buyer).confirmed
    if not clean:
        assert state.one("表5.1").confirmed
    assert state.id != inputs.matched.id and state.package == "1"
    current = save(client, fetch(client, state), offer())
    verify_totals(current)
    ready = recalculate(client, current, materials=inputs.matched.materials, confirmed=True)
    return Start(_advance(group, ready), inputs.report, inputs.history)


def _layout(group: Group, base: Baseline, section: str) -> Case:
    view_before = view(group.peer, base.book)
    ticket = submit(group, view_before, DEFAULT)
    ready = done(group, ticket)
    verified(base, stored(group, ready))
    path = route(ready, REVIEWS)
    denied(group.peer.get(path, params={"revision": ready.revision}), 409, "STAGE_CONFLICT")
    assert ready.proof
    body = request(ready.revision, proofId=ready.proof.proofId)
    denied(group.first.post(path, json=body), 409, "STAGE_CONFLICT")
    current = confirm_layout(group, ready)
    verified(base, stored(group, current))
    return Case(base, section, current)


def case(group: Group, probe: Probe, inputs: Start) -> Case:
    """完成大纲、正文与真实排版，核对未启动终审前态及其真实证据。"""
    page, key, section = chapters(group, probe, inputs)
    base = confirmed(group, page, key, section)
    result = _layout(group, base, section)
    assert result.current.states[5] == "not_started"
    return result


def revise(group: Group, before: Case, previous: Page, text: str) -> Case:
    """以正式接口改稿并重确认，核对旧版失效、三入口拒绝和排版复验。"""
    old = book(group.peer, previous)
    changed = change(group, old, before.section, action="save", text=text, confirmed=True)
    assert changed.states[3:] == ["in_progress", "needs_review", "needs_review"]
    locked(group.first, tables(group.first, changed), 6)
    path = route(changed, REVIEWS)
    denied(group.first.get(path, params={"revision": changed.revision}), 409, "STAGE_CONFLICT")
    attempt = request(changed.revision, review=previous.review, formats=["pdf"], confirmed=True)
    denied(group.first.post(route(changed, EXPORTS), json=attempt), 409, "STAGE_CONFLICT")
    checked = change(group, changed, before.section, "confirmations", confirmed=True)
    current = book(group.peer, confirm(group, checked, 4))
    assert current.states[4:] == ["needs_review", "needs_review"]
    new = _layout(group, freeze(group, current, before.base.key), before.section)
    assert new.current.states[5] == "needs_review" and new.current.proof
    assert new.current.proof.proofId != previous.proofId
    return new
