"""以两组同类合成材料核对语义差异，模型只见匿名要点，判断仍由业务服务复核。
来源页和评分条件从实际授权上传、确认，断言依据是预先给定的合成事实。
"""

import json
from collections.abc import Callable

import httpx

from scripts.dev.local_stack import Stack
from tests.deepseek_stub import Stub
from tests.m1.scenarios import JOBS, PROJECTS
from tests.m2.materials import PDF, Upload, _page, pdf
from tests.m2.service import Group
from tests.m2.wire import ASSETS, Asset, Change, Listing, Receipt, denied, read, request
from tests.m3.materials import CLOSE, OPEN
from tests.m3.review import _review, advance
from tests.m3.wire import SCAN, State, finish, route, select, upload, wait
from tests.m4.prices import offer, save, verify_totals
from tests.m4.wire import Match, fetch, recalculate
from tests.m5.materials import TITLES
from tests.m5.outline import _node
from tests.m5.wire import OUTLINE, PLAN, Book, Mapped, Node, book, outline
from tests.m7.samples import tender
from tests.m7.seed import _material, seed
from tests.trial.controls import ask, configure
from tests.trial.journey import TITLE, _bindings, _confirm, _decide, _queued
from tests.trial.ledger import inspect, paired
from tests.trial.test_configuration import PRO

LIMIT = "故障响应时间不超过2小时"
REPORT = "兼容检测报告"
WRITER = "section-draft-writer"


def _choose(client: httpx.Client, doc: Upload) -> State:
    data = upload(doc, title=TITLE, deadline=CLOSE, maxBidLimitWan="488.00")
    ack = read(client.post(PROJECTS, json=data), Receipt, 202)
    return select(client, finish(client, ack, SCAN), "1")


def _terms(client: httpx.Client) -> None:
    for duration, confidence in (("九十日", "72.00"), ("120日", "63.00")):
        doc = pdf(
            "term",
            ("第一章 招标公告", "第二章 投标人须知", "3.3.1 投标有效期不得低于" + duration + "。"),
            ("标包 1", "第五章 供货要求", "5.1 ★最高投标限价488万元，超过即否决"),
            ("标包 2", "第五章 供货要求", "5.1 ★最高投标限价165万元"),
        )
        state = _choose(client, doc)
        value = state.one("有效期")
        assert value.source == "ai" and value.confidence == confidence
        assert value.manual and not value.confirmed
        assert state.one("488万元").critical
        assert not any("165万元" in r.original for r in state.rows)
    for change, expected in (("上调", "限价和分项合计"), ("下调", "分项成本与漏项风险")):
        payload = ask(state, 1, "报价" + change + "后如何核对？")
        result = client.post(route(state, "assistant-messages"), json=payload)
        assert result.status_code == 200 and expected in result.json()["answer"]
        assert not result.json()["sources"] and "缺少可引用" in result.json()["answer"]


def _score(client: httpx.Client) -> tuple[State, str]:
    with OPEN(stream=tender().body, filetype="pdf") as doc:
        _page(doc, ("第三章 评标办法", "3.8 技术服务评分：" + LIMIT + "。"))
        doc.move_page(len(doc) - 1, 3)
        state = _choose(client, Upload("check.pdf", PDF, bytes(doc.tobytes(no_new_id=True))))
    score = state.one(LIMIT)
    assert score.table == "scoring" and score.package == "1"
    form = request(state.revision, mode="single", items=[score.id], edits={score.id: LIMIT + "。"})
    corrected = _review(client, state, form, 1, 0)
    assert corrected.one(LIMIT).confirmed and corrected.one(LIMIT).text == LIMIT + "。"
    return advance(client, corrected), score.anchorId


def _materials(client: httpx.Client, state: State) -> tuple[Match, Asset]:
    seed(client)
    fields = {"supplier": "样本供应方", "model": "M8", "parameters": REPORT}
    report = _material(
        client, "product", pdf("material", ("样本供应方", "M8", REPORT)), "合成材料", fields
    )
    assert any(f.page == 1 and f.name == "parameters" and f.value == REPORT for f in report.fields)
    priced = save(client, fetch(client, state), offer())
    verify_totals(priced)
    materials = _bindings(client)
    materials.append({"id": report.id, "revision": report.revision, "purpose": "compatProof"})
    ready = recalculate(client, priced, materials=materials, confirmed=True)
    assert ready.totals == priced.totals and ready.offer == priced.offer
    assert "compatProof" not in ready.finding("STAR_3", "red").missing
    assert "compatLetter" in ready.finding("STAR_3", "red").missing
    assert "功率测试报告" in ready.finding("POWER", "amber").advice
    assert "风速" in ready.finding("WIND", "amber").advice
    return ready, report


def _chapters(client: httpx.Client) -> tuple[Book, Node, Node]:
    state, anchor = _score(client)
    match, report = _materials(client, state)
    ticket = _queued(client, _decide(client, match), PLAN, "outline_plan")
    tree = outline(client, ticket)
    assert tree.status == "ready" and any(s.anchorId == anchor for s in tree.scores)
    roots = [n.model_copy(update={"scores": []}) for n in tree.nodes]
    parent = next(n.id for n in roots if n.title == TITLES[-1] and not n.parent)
    training = _node(parent, "培训服务方案", [anchor])
    patrol = _node(
        parent, "设备巡检方案", [s.anchorId for s in tree.scores if s.anchorId != anchor]
    )
    assets = read(client.get(ASSETS), Listing[Asset]).items
    contracts = {a.id for a in assets if a.category == "contract" and not a.missing}
    ref = next(s for s in tree.assets if s.page == 2 and s.id in contracts)
    contract = read(client.get(f"{ASSETS}/{ref.id}"), Asset)
    assert contract.revision == ref.revision and any(
        f.name == "date" and f.page == 2 for f in contract.fields
    )
    training.assets = [ref]
    patrol.assets = [
        s for s in tree.assets if (s.id, s.revision, s.page) == (report.id, report.revision, 1)
    ]
    assert len(patrol.assets) == 1
    payload = request(
        tree.revision, nodes=[n.model_dump() for n in [*roots, training, patrol]], confirmed=False
    )
    mapped = read(client.put(route(tree, OUTLINE), json=payload), Mapped)
    assert mapped.coverage.ready
    return book(client, _confirm(client, mapped, 3)), training, patrol


def _draft(client: httpx.Client, item: Book, node: Node, expected: str = "succeeded") -> Book:
    before = item.one(node.id)
    assert before.assets == node.assets and before.scores == node.scores
    data = request(item.revision, version=before.version)
    response = client.post(route(item, f"sections/{node.id}/drafts"), json=data)
    if item.job:
        # 前次传输故障使持久任务失败，必须在原任务上显式重试，不得另建草稿任务。
        assert expected == "failed" and item.status == "processing"
        denied(response, 409, "JOB_CONFLICT")
        receipt = Receipt(id=item.id, revision=item.revision, job=item.job)
        failed = wait(client, receipt, "chapter_draft", "failed")
        retry = client.post(f"{JOBS}/{failed.id}/retries", json=request(failed.revision))
        ack = read(retry, Change, 202)
        assert (ack.id, ack.revision) == (failed.id, failed.revision + 1)
    else:
        receipt = read(response, Receipt, 202)
    wait(client, receipt, "chapter_draft", expected)
    result = book(client, receipt)
    after = result.one(node.id)
    assert after.human == before.human and not after.confirmed
    if expected == "failed":
        assert after.draft == before.draft
    return result


def _negative(stack: Stack, group: Group, stub: Stub, item: Book, other: Node) -> Book:
    client = group.first
    original = stub.inspect
    assert original
    for invalid in (
        "评分要求：" + LIMIT + "。",
        "我方承诺" + LIMIT + "。",
        "评分要求：故障响应时间不超过3小时。",
    ):

        def change(packet: bytes, text: str = invalid) -> bool:
            if not original(packet):
                return False
            if stub.calls[-1] == WRITER:
                stub.content = json.dumps({"text": text})
            return True

        stub.inspect = change
        try:
            start = stub.attempts
            prior = item.one(other.id)
            assert prior.draft and "维护人员" in prior.draft
            item = _draft(client, item, other)
            section = item.one(other.id)
            assert section.fallback and not section.confirmed
            assert section == prior.model_copy(update={"fallback": True})
            assert invalid not in section.draft and LIMIT not in section.draft
            assert "3小时" not in section.draft and "我方承诺" not in section.draft
            assert book(client, item).one(other.id) == section
            results = paired(stack, group, stub)[2 * start + 1 :: 2]
            assert [(r.skill, r.status) for r in results if r.skill == WRITER] == [
                (WRITER, "rejected")
            ]
            assert all(r.status == "succeeded" for r in results if r.skill != WRITER)
        finally:
            stub.inspect = original
            stub.content = None
    return item


def _unavailable(client: httpx.Client, stub: Stub, item: Book, other: Node) -> None:
    """普通传输错误不得降级。原任务失败，重复建任务冲突，再按最新任务版本重试。"""
    start = stub.attempts
    stub.status = 503
    try:
        failed = _draft(client, item, other, "failed")
        assert failed.job and failed.one(other.id) == item.one(other.id)
        retried = _draft(client, failed, other, "failed")
        assert retried.job == failed.job and retried.one(other.id) == item.one(other.id)
        assert stub.calls[start:] == [WRITER, WRITER]
    finally:
        stub.status = 200


def _watch(verify: Callable[[bytes], bool], stub: Stub, seen: set[str]) -> Callable[[bytes], bool]:
    semantic = stub.inspect
    assert semantic

    def observe(raw: bytes) -> bool:
        assert verify(raw)
        payload = json.loads(json.loads(raw)["messages"][1]["content"])
        data = payload["data"]
        if payload["skill"] == "tender-clause-extract":
            for row in data["facts"]:
                seen.update({"90日", "120日"}.intersection(row["topics"]))
        if payload["skill"] == "assistant-message":
            seen.update({"上调", "下调"}.intersection(data["question"]["topics"]))
        if payload["skill"] == WRITER:
            for point in data["points"]:
                if point["kind"] == "title":
                    seen.update({"培训", "巡检"}.intersection(point["terms"]))
                if point["kind"] == "evidence":
                    seen.update({"检测报告", "合同"}.intersection(point["terms"]))
        return semantic(raw)

    return observe


def compare(stack: Stack, group: Group, stub: Stub) -> None:
    """替身按真实要点答复，核对可信复述、跨章误用与不可靠承诺。"""
    seen: set[str] = set()
    stub.inspect = _watch(inspect(stack, group, stub), stub, seen)
    configure(group, stub)
    client = group.first
    _terms(client)
    before, training, patrol = _chapters(client)
    first = _draft(client, before, training)
    text = first.one(training.id).draft
    assert "评分要求：" + LIMIT + "。" in text and "实操演练" in text
    assert "合同" in text and "检测报告" not in text
    last = _draft(client, first, patrol)
    value = last.one(patrol.id).draft
    assert "维护人员" in value and "检测报告" in value
    assert "合同" not in value and LIMIT not in value
    assert "待补充" in text and "待补充" in value
    assert seen == {"培训", "巡检", "合同", "检测报告", "上调", "下调", "90日", "120日"}
    local = _negative(stack, group, stub, last, patrol)
    _unavailable(client, stub, local, patrol)
    rows = paired(stack, group, stub)
    assert all(r.model == PRO for r in rows)
    results = [r.status for r in rows[1::2] if r.skill == WRITER]
    assert results[-5:] == ["rejected"] * 3 + ["failed"] * 2
    print("期限、方向、章节、授权页和数字句对照通过，起止账", len(rows), flush=True)
