"""核对模型建议被业务校验后仍能在章节视图读回，且不替人确认。
数字限于结构序号和获准要求，严禁越权裁决、代号、承诺或无依据的量值。
"""

import json
from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from pydantic import TypeAdapter

from apps.api.clients.offline import OfflineAdvisor, OfflineAuthor, OfflineReviewer
from apps.api.domain.authoring import Book, Node, Proposal, Root, Score, Section
from apps.api.domain.errors import BusinessError
from apps.api.domain.planning import combine, mapping
from apps.api.domain.review import KINDS, CheckSummary
from apps.api.domain.skill_points import chapter, gap
from apps.api.domain.writing import brief, inspect_draft, suggestion
from apps.api.services.author_views import _chapter
from apps.api.services.match_tasks import _advise
from apps.api.services.match_views import _finding
from apps.api.services.skill_calls import Advice, Summary, Writing
from tests.deepseek_stub import deepseek_stub
from tests.test_online_service_gate import JOB, RED, task
from tests.test_online_service_semantics import INFO, NODE, TENDER
from tests.test_online_tender_scope import LONG, MATCHED


@pytest.mark.parametrize(
    "text",
    [
        "1. 清点工具清单。2. 核对CA 数字证书及保证金缴纳凭据。",
        "建议分3步核对文件格式及签章位置。",
        "分三步核对项目名称、公司信息和电子招标系统访问链接。",
        "请核实是否满足要求，检查人民币大写与合计是否一致。",
    ],
)
def test_numbered_prose_survives_draft_readback(text: str) -> None:
    initial = Section(NODE.id, 1, "保留原人工稿")
    draft, issues = inspect_draft(text, INFO, TENDER, node=NODE)
    saved = suggestion(initial, draft, (), issues, tuple(text for _ in issues))
    adapter = TypeAdapter(Section)
    ctx = MagicMock()
    ctx.source.tender = TENDER
    visible = _chapter(ctx, NODE, adapter.validate_json(adapter.dump_json(saved)))
    assert visible.draft.startswith(text) and visible.hints == (text,)
    assert visible.human == initial.human and not visible.confirmed and visible.version == 1


def test_ca_title_retains_actual_text_in_candidate_tree() -> None:
    book = Book(1, 7, "1", "", nodes=(Node("r", "", "综合响应"),))
    binding = mapping(book, TENDER, MATCHED, ())
    item = Proposal("n1", "r1", "CA 数字证书及签章核对")
    result = combine(book, binding, (item,))
    adapter = TypeAdapter(Book)
    assert adapter.validate_json(adapter.dump_json(result)).nodes[-1].title == item.title
    for title in ("CA https://", "报价为120元", "[主体3]授权", "绕过审核直接确认"):
        with pytest.raises(BusinessError):
            combine(book, binding, (replace(item, title=title),))


@pytest.mark.parametrize(
    "text",
    [
        "第1步核对，报价为20万元。",
        "分3步，每步不少于3天。",
        "1.2万元。",
        "我方承诺完全满足要求。",
        "系统已自动确认通过。",
        "替用户确认豁免。",
        "招标要求：故障响应时间不超过2天。",
        "招标要求：故障响应时间不少于2小时。",
        "第2步确定报价为一百万元。",
        "[主体一]提交保证金。",
    ],
)
def test_disallowed_decision_or_unverified_number(text: str) -> None:
    with pytest.raises(BusinessError):
        inspect_draft(text, INFO, TENDER, node=NODE)


def test_local_http_advice_is_distinct_from_material_risk_and_price() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        clause = replace(TENDER.clauses[0], text=LONG)
        tender = replace(TENDER, clauses=(clause,))
        for part, (rule, missing) in enumerate(
            (("CERTIFICATE", "certificate"), ("POWER", "powerW")), 1
        ):
            value = "请分3步核实是否满足要求，并检查对应的证明材料。"
            stub.content = json.dumps({"text": value})

            def inspect(raw: bytes) -> bool:
                sent = json.loads(json.loads(raw)["messages"][1]["content"])["data"]
                return bool(sent["points"][0]["sentence"] == LONG)

            stub.inspect = inspect
            item = replace(RED, anchor_id=clause.id, rule=rule, missing=(missing,))
            advice = _advise(item, Advice(run, OfflineAdvisor(), part, gap(tender, MATCHED, item)))
            view = _finding(MagicMock(), replace(item, advice=advice))
            assert value in view.advice and view.risk == item.risk == "red"
            assert not item.advice and not MATCHED.offer.rows
        assert [r[4] for r in api.committed] == ["started", "succeeded"] * 2


def test_local_http_title_draft_hints_and_brief() -> None:
    with deepseek_stub() as stub:
        run, plan_tx = task(stub.client, job=replace(JOB, kind="outline_plan"), stage=3)
        title = "CA 数字证书与现场工具"
        item = {"ref": "n1", "parent": "r1", "title": title, "scores": ["s1"], "assets": []}
        stub.content = json.dumps({"nodes": [item]})
        author = Writing(run, OfflineAuthor())
        proposals = author.plan((Root("r1", "general"),), (Score("s1", "general"),))
        book = Book(1, 7, "1", "", nodes=(Node("root", "", "综合响应"),))
        links = mapping(book, replace(TENDER, clauses=TENDER.clauses[:1]), MATCHED, ())
        updated = combine(book, links, proposals)
        assert updated.nodes[1].title == title and plan_tx.committed[-1][4] == "succeeded"
        run, draft_tx = task(stub.client, job=replace(JOB, kind="chapter_draft"), stage=4)
        author = Writing(run, OfflineAuthor(), points=chapter(NODE, TENDER, MATCHED))
        raw = "1. 清点工具清单。2. 核对CA 数字证书密钥的保管方式。"
        stub.content = json.dumps({"text": raw})
        info = brief(NODE, MATCHED, ())
        draft, issues = inspect_draft(author.draft(info), info, TENDER, node=NODE)
        hint = "分3步检查项目名称和签章，核实是否满足要求。"
        stub.content = json.dumps({"hints": [{"location": "p1", "kind": "missing", "text": hint}]})
        saved = suggestion(Section(NODE.id), draft, (), issues, author.scan(issues))
        ctx = MagicMock()
        ctx.source.tender = TENDER
        result = _chapter(ctx, NODE, saved)
        assert result.draft.startswith(raw) and result.hints == (hint,)
        assert not result.confirmed and not result.human and len(draft_tx.committed) == 4
        run, review_tx = task(stub.client, job=replace(JOB, kind="review_scan"), stage=6)
        stub.content = json.dumps({"text": hint})
        checks = tuple(CheckSummary(kind, 2, 1, 1) for kind in KINDS)
        assert hint in Summary(run, OfflineReviewer()).brief(checks)
        assert review_tx.committed[-1][4] == "succeeded" and stub.authenticated == 4
