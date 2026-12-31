"""用一个已登录的临时成员走公开接口，复用于回环替身与隔离持久实例。
原件、分包、证据、报价和版本都由真实服务处理，不造数据库前态。
"""

import httpx

from tests.m1.scenarios import PROJECTS
from tests.m2.wire import ASSETS, Asset, Change, Form, Listing, Receipt, read, request
from tests.m3.materials import CLOSE
from tests.m3.review import advance
from tests.m3.wire import SCAN, Advance, finish, route, select, upload, wait
from tests.m4.decisions import DEFER, EXPLANATION, REASON
from tests.m4.evidence import SCOPE
from tests.m4.materials import profile
from tests.m4.prices import offer, save, verify_totals
from tests.m4.wire import Match, Outcome, fetch, recalculate
from tests.m5.materials import TITLES
from tests.m5.outline import _node
from tests.m5.wire import OUTLINE, PLAN, Book, Mapped, Saved, book, outline
from tests.m6.access import DEFAULT
from tests.m6.wire import JOB, LAYOUTS
from tests.m6.wire import view as layout
from tests.m7.samples import tender
from tests.m7.seed import seed
from tests.m7.wire import REVIEWS, Page, view

TITLE = "配电设备采购与技术资料长标题联调项目" * 3
BODY = "本轮人工复核方案，依据原件逐项确认。"


def _confirm(client: httpx.Client, item: Change, stage: int) -> Advance:
    url = route(item, f"stages/{stage}/confirmations")
    receipt = read(client.post(url, json=request(item.revision, confirmed=True)), Advance)
    assert (receipt.id, receipt.revision, receipt.stage) == (item.id, item.revision + 1, stage + 1)
    return receipt


def _queued(
    client: httpx.Client, item: Change, suffix: str, kind: str, **fields: object
) -> Receipt:
    response = client.post(route(item, suffix), json=request(item.revision, **fields))
    ticket = read(response, Receipt, 202)
    assert ticket.id == item.id
    wait(client, ticket, kind)
    return ticket


def _bindings(client: httpx.Client) -> list[Form]:
    items = read(client.get(ASSETS), Listing[Asset]).items
    contracts = [a for a in items if a.category == "contract" and not a.missing]
    [valid] = [a for a in items if a.category == "qualification" and a.risk == "valid"]
    assert contracts and all(a.status == "ready" for a in [valid, *contracts])
    sources = {"同类业绩" + row.code: row for row in profile().contracts_performance}
    materials: list[Form] = []
    for asset in contracts:
        row = sources[asset.title]
        assert row.has_scope_page
        materials.append(
            {
                "id": asset.id,
                "revision": asset.revision,
                "purpose": "contract",
                "signedDate": row.signed_date.isoformat(),
                "voltageKv": str(row.voltage_kv),
                "scope": SCOPE,
            }
        )
    materials.append({"id": valid.id, "revision": valid.revision, "purpose": "certificate"})
    return materials


def matching(client: httpx.Client) -> Match:
    """上传合成资料、双包 PDF 并选包逐项确认。核对人工报价、金额、红线与证据。"""
    seed(client)
    data = upload(tender(), title=TITLE, deadline=CLOSE, maxBidLimitWan="488.00")
    receipt = read(client.post(PROJECTS, json=data), Receipt, 202)
    chosen = select(client, finish(client, receipt, SCAN), "1")
    assert chosen.one("488万元").package == "1" and chosen.one("表5.1")
    assert not any("165万元" in row.original for row in chosen.rows)
    state = advance(client, chosen)
    priced = save(client, fetch(client, state), offer())
    verify_totals(priced)
    ready = recalculate(client, priced, materials=_bindings(client), confirmed=True)
    assert ready.offer == priced.offer and ready.totals == priced.totals
    assert ready.finding("CERTIFICATE", "green").evidence
    assert ready.finding("STAR_1", "red").missing and ready.finding("STAR_3", "red").missing
    assert ready.finding("WIND", "amber").advice and ready.finding("POWER", "amber").advice
    return ready


def _decide(client: httpx.Client, item: Match) -> Advance:
    for row in item.findings:
        if row.risk == "green":
            assert not row.advice
            continue
        assert row.advice
        action, reason = (DEFER, REASON) if row.risk == "red" else ("manual_note", EXPLANATION)
        form = item.form(finding=row.id, action=action, reason=reason, confirmed=True)
        result = read(client.post(route(item, "decisions"), json=form), Outcome)
        assert result.risk == row.risk
        item = fetch(client, result)
    return _confirm(client, item, 2)


def _mapped(client: httpx.Client, prior: Advance) -> tuple[Book, str]:
    ticket = _queued(client, prior, PLAN, "outline_plan")
    tree = outline(client, ticket)
    assert tuple(n.title for n in tree.nodes if not n.parent) == TITLES
    assert tree.status == "ready" and tree.scores and tree.assets
    parent = next(n.id for n in tree.nodes if n.title == TITLES[-1] and not n.parent)
    chapter = _node(parent, "设备巡检与响应核对", [s.anchorId for s in tree.scores])
    chapter.assets = [tree.assets[0]]
    roots = [n.model_copy(update={"scores": []}) for n in tree.nodes]
    payload = request(
        tree.revision, nodes=[n.model_dump() for n in [*roots, chapter]], confirmed=False
    )
    mapped = read(client.put(route(tree, OUTLINE), json=payload), Mapped)
    assert mapped.coverage.ready and mapped.coverage.percent == "100.00"
    return book(client, _confirm(client, mapped, 3)), chapter.id


def _save(client: httpx.Client, item: Book, key: str, *, confirm: bool = False) -> Book:
    section = item.one(key)
    form = request(item.revision, version=section.version, confirmed=True)
    url = route(item, f"sections/{key}")
    if confirm:
        response = client.post(url + "/confirmations", json=form)
    else:
        response = client.put(url, json={**form, "text": BODY, "action": "save"})
    receipt = read(response, Saved)
    result = book(client, receipt)
    assert result.one(key).confirmed == confirm
    assert result.one(key).version == section.version + int(not confirm)
    return result


def author(client: httpx.Client, match: Match) -> tuple[Book, str]:
    """真实发起 AI 草稿，人工保存后逐章确认，正文与版本不得被草稿覆盖。"""
    before, key = _mapped(client, _decide(client, match))
    original = before.one(key)
    ticket = _queued(
        client, before, f"sections/{key}/drafts", "chapter_draft", version=original.version
    )
    item = book(client, ticket)
    draft = item.one(key)
    assert draft.draft and draft.version == original.version and draft.human == original.human
    for part in item.sections:
        if part.confirmed:
            continue
        if part.mode == "text" and not part.human:
            item = _save(client, item, part.id)
        item = _save(client, item, part.id, confirm=True)
    assert item.one(key).human == BODY and all(p.confirmed for p in item.sections)
    return book(client, _confirm(client, item, 4)), key


def typeset(client: httpx.Client, item: Book) -> Page:
    """按当前版实际渲染并检查每项零字差异，确认后才读终审入口。"""
    ticket = _queued(client, item, LAYOUTS, JOB, source="manual", config=DEFAULT.model_dump())
    ready = layout(client, ticket)
    assert ready.status == "ready" and ready.proof and ready.proof.passed
    proof = ready.proof
    assert proof.added == proof.deleted == 0 and not proof.failures
    assert proof.comparisons and all(p.before == p.after for p in proof.comparisons)
    assert all(check.passed for check in ready.checks)
    assert any(p.area == "attachment" for p in ready.pages)
    page = view(client, _confirm(client, ready, 5))
    assert page.proofId == proof.proofId and page.status == "empty"
    return page


def scan(client: httpx.Client, page: Page) -> Page:
    """异步五检只取当前有效证明，报告统计由旧套件独立复算。"""
    ticket = _queued(client, page, REVIEWS, "review_scan", proofId=page.proofId)
    result = view(client, ticket)
    assert result.status == "ready" and result.review == ticket.job
    assert result.proofId == page.proofId and result.brief and not result.canExport
    return result
