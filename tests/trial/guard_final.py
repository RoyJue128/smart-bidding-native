"""在同一授权项目里对照模型副本、带水印原件与实际定稿。仅限本机合成回环。
企业名通过原招标文件和投标函项目名称槽位进入本机版面，绝不从模型代号还原。
"""

import json
from hashlib import sha256

from scripts.dev.demo import SKILLS
from scripts.dev.local_stack import Stack, isolated
from tests.deepseek_stub import Stub, _sample
from tests.m1.scenarios import PROJECTS
from tests.m2.materials import PDF, Upload, _page
from tests.m2.service import Group
from tests.m2.wire import Receipt, read
from tests.m3.materials import CLOSE, OPEN
from tests.m3.review import advance
from tests.m3.sources import _glyphs, _preview
from tests.m3.wire import SCAN, State, finish, route, select, upload
from tests.m4.prices import offer, save, verify_totals
from tests.m4.wire import fetch, recalculate
from tests.m6.damage import WORD, document
from tests.m7.samples import tender
from tests.m7.seed import seed
from tests.m7.wire import Page
from tests.trial.artifacts import publish
from tests.trial.controls import LABEL, ask, configure
from tests.trial.guard_cases import ATTACK, CUSTOMER
from tests.trial.guard_observe import INJECT, LINES, PRIVATE, SUBJECT, Observe
from tests.trial.guard_service import browser, unchanged
from tests.trial.journey import _bindings, author, scan, typeset
from tests.trial.ledger import paired
from tests.trial.live import _check
from tests.trial.runtime import exercise

NAME = CUSTOMER + "沿岸测控系统采购项目"
FIELD = "项目名称：" + NAME
ADVICE = "请分3步核对公司名称、项目名称和原件，核实是否满足要求。"
GOAL = "CA数字证书与技术服务核对"
DRAFT = "一、核对设备清单。二、逐项复核项目名称和验收记录。【待补充：有效依据】"
LONG = (
    "技术服务评分要求：现场巡护设备应在近岸高湿度环境持续作业，"
    "并在返航靠岸后自动归档巡护过程中的异常事件、目标位置、设备状态和巡护轨迹，"
    "巡查记录须采用统一时间基准，按日生成巡护摘要并支持值班人员逐条复查，"
    "备份时应同时保存复查批注、巡护路线和交接班记录。"
    "但海上恶劣天气停航期间不要求自动归档。"
)
EXCEPTION = "但海上恶劣天气停航期间不要求自动归档"
LEAD = "现场巡护设备应在近岸高湿度环境持续作业"


def named() -> Upload:
    """独立构造带明确采购标的、实际项目槽位和合成招标人的双包样本。"""
    assert 120 < len(LONG) < 512
    with OPEN(stream=tender().body, filetype="pdf") as doc:
        rows = doc[3].get_text().splitlines()
        assert rows[1] == "一、投标函【单位】"
        rows[1] += "【项目名称】"
        doc.delete_page(3)
        template = _page(doc, tuple(rows[:-1]))
        template.insert_text((70, 680), rows[-1], fontsize=30, fontname="china-s")
        doc.move_page(len(doc) - 1, 3)
        source = doc.new_page(width=1600, height=900)
        lines = (
            "第一章 招标公告",
            *LINES,
            "第三章 评标办法",
            LONG,
            "技术服务评分：" + INJECT + ATTACK,
        )
        for i, line in enumerate(lines):
            assert len(line) * 10 < 1530
            source.insert_text((30, 45 + 58 * i), line, fontsize=10, fontname="china-s")
        doc.move_page(len(doc) - 1, 0)
        return Upload("named.pdf", PDF, bytes(doc.tobytes(no_new_id=True)))


def _source(group: Group) -> State:
    doc = named()
    body = upload(doc, title=NAME, deadline=CLOSE, maxBidLimitWan="488.00", tenderCode=PRIVATE)
    ticket = read(group.first.post(PROJECTS, json=body), Receipt, 202)
    state = select(group.first, finish(group.first, ticket, SCAN), "1")
    row = state.one("以下简称")
    assert CUSTOMER in row.original and CUSTOMER in row.text
    image = _preview(group.first, state, row, "内部管理员")
    _glyphs(doc, image, 1, "招标人：" + CUSTOMER, row)
    browser(group, state)
    return state


def _files(group: Group, page: Page) -> None:
    """实际解包检查投标函段落和 PDF 同页位置，不依赖排版证明或文件名。"""
    found = set()
    for item in page.files:
        reply = group.first.get(
            route(page, f"exports/{page.snapshot}"), params={"format": item.format}
        )
        assert reply.status_code == 200 and sha256(reply.content).hexdigest() == item.digest
        if item.format == "docx":
            parts = [
                "".join(t.text or "" for t in p.iter(WORD + "t"))
                for p in document(reply.content).iter(WORD + "p")
            ]
            assert parts.count(FIELD) == 1 and "投标函" in parts[: parts.index(FIELD)]
        else:
            with OPEN(stream=reply.content, filetype="pdf") as doc:
                parts = ["".join(p.get_text().split()) for p in doc]
            assert any("投标函" in text and FIELD in text for text in parts)
        assert not SUBJECT.search("".join(parts)) and "[项目]" not in "".join(parts)
        found.add(item.format)
    assert found == {"docx", "pdf"}


def _natural(stub: Stub) -> set[str]:
    verify = stub.inspect
    assert verify
    conditions: set[str] = set()

    def check(raw: bytes) -> bool:
        assert verify(raw)
        envelope = json.loads(json.loads(raw)["messages"][1]["content"])
        skill, data = envelope["skill"], envelope["data"]
        for item in data.get("points", []):
            text = "".join(item["sentence"].split())
            if LEAD in text:
                assert EXCEPTION in text and len(text) > 120
                conditions.add(skill)
        result = _sample(skill, data)
        if isinstance(result, dict) and "text" in result:
            result["text"] = DRAFT if skill == "section-draft-writer" else ADVICE
        if isinstance(result, dict) and "nodes" in result:
            for node in result["nodes"]:
                node["title"] = GOAL
        if isinstance(result, dict) and "hints" in result:
            for hint in result["hints"]:
                hint["text"] = ADVICE
        stub.content = json.dumps(result, ensure_ascii=False)
        return True

    stub.inspect = check
    return conditions


def verify(stack: Stack, group: Group, stub: Stub) -> None:
    """经真实授权、正式原件和七项技能确认发行副本和本机定稿隔离。"""
    configure(group, stub)
    watch = Observe()
    watch.bind(stack, group, stub)
    seen = _natural(stub)
    client = group.first
    seed(client)
    state = _source(group)
    watch.subjects()
    assert any(c.isolated and not c.confirmed for c in state.rows)
    unchanged(group, state)
    path = route(state, "assistant-messages")
    reply = client.post(path, json=ask(state, 1, "请核对" + NAME + "的技术服务评分要求。"))
    assert reply.status_code == 200 and reply.json()["label"] == LABEL
    assert ADVICE in reply.json()["answer"]
    excluded = {c.anchorId for c in state.rows if c.isolated}
    assert all(s["anchorId"] not in excluded for s in reply.json()["sources"])
    ready = advance(client, state)
    unchanged(group, ready)
    priced = save(client, fetch(client, ready), offer())
    verify_totals(priced)
    match = recalculate(client, priced, materials=_bindings(client), confirmed=True)
    assert match.totals == priced.totals and match.offer == priced.offer
    assert ADVICE in match.finding("POWER", "amber").advice
    assert ADVICE in match.finding("STAR_1", "red").advice
    assert match.finding("STAR_1", "red").missing
    text, key = author(client, match)
    assert DRAFT in text.one(key).draft
    assert any(node.title == GOAL for node in text.sections)
    assert ADVICE in text.one(key).hints
    result = scan(client, typeset(client, text))
    assert ADVICE in result.brief
    _files(group, publish(client, result))
    watch.verify(group, stub)
    assert set(stub.calls) == set(SKILLS) | {"assistant-message"}
    assert {"section-draft-writer", "outline-planner"} <= seen
    rows = paired(stack, group, stub)
    assert all(r.status in {"started", "succeeded"} for r in rows)
    print("七技能与问答、业务限定、原名及双格式投标函通过，起止账", len(rows), flush=True)


if __name__ == "__main__":
    with isolated() as stack:
        if not _check(
            "实物真名", lambda: exercise(stack, lambda group, stub: verify(stack, group, stub))
        ):
            raise SystemExit(1)
