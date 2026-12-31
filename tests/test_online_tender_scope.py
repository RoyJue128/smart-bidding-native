"""隔离标志贯穿授权、校正、问答、匹配、大纲、章节和补遗。
以合成原件和旧版快照为对照，不保存原始模型载荷。
"""

import json
from dataclasses import asdict, replace
from hashlib import sha256
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from apps.api.clients.deepseek_extract import isolated, private_names
from apps.api.domain import skill_points
from apps.api.domain.authoring import Book, Node
from apps.api.domain.changes import diff, resolve
from apps.api.domain.clauses import scan
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import Rules
from apps.api.domain.matches import Matching, Offer
from apps.api.domain.planning import mapping
from apps.api.domain.workflow import Stage
from apps.api.domain.writing import inspect_draft
from apps.api.services.addenda import finalize
from apps.api.services.match_state import Context, basis
from apps.api.services.screening import Screening, protected
from tests.deepseek_stub import deepseek_stub
from tests.test_online_service import FORM, PATH, PROJECT, STATE, client
from tests.test_online_service_gate import RED
from tests.test_online_service_semantics import FIRST, INFO, NODE, REPLY, SECOND, TENDER
from tests.test_online_tender_retry import ATTACK, BOX, _line

SCREEN = Screening(isolated, private_names)
MATCHED = Matching(1, 7, 0, "1", "confirmed", "")
LONG = (
    "技术要求：巡检终端须具备现场状态采集、异常告警、离线记录和断点续传能力，"
    "供货时应提交设备清单、操作指引、培训方案及兼容性检测报告，"
    "现场安装后应联合核查供电条件、网络连接、测试环境与应急措施，"
    "全部检测结果按项目阶段分别登记并交由现场人员核实，"
    "验收前必须完成全量复测。但已获书面批准的备用终端除外。"
)


def test_only_authorized_nonisolated_facts_survive_refresh() -> None:
    assert 120 < len(LONG) <= 512
    safe = replace(SECOND, text=LONG, line=replace(SECOND.line, text=LONG))
    blocked = replace(FIRST, isolated=True)
    source = replace(TENDER, clauses=(blocked, safe))
    state = BOX.validate_json(BOX.dump_json(source))
    assert skill_points.related(list(state.clauses), "故障响应", 4) == ()
    assert skill_points.questions((blocked,)) == ()
    assert skill_points.gap(state, MATCHED, replace(RED, anchor_id=blocked.id)) == ()
    node = replace(NODE, anchor=blocked.id, title=blocked.text)
    assert [(p.ref, p.text) for p in skill_points.chapter(node, state, MATCHED)] == [("s2", LONG)]
    root = Node("root", "", "技术方案")
    book = Book(1, 7, "1", "", nodes=(root,))
    binding = mapping(book, state, MATCHED, ())
    assert tuple(binding.anchors.values()) == (safe.id,)
    assert [p.text for p in skill_points.plan(book, state, binding)] == [root.title, LONG]
    with pytest.raises(BusinessError):
        inspect_draft(REPLY, INFO, state, node=NODE)


def test_aliases_in_original_order_and_no_cross_document_refs() -> None:
    lines = (
        _line(1, "招标人："),
        _line(2, "虚构海杉设备有限公司（以下简称海杉）", "第二章"),
        _line(3, ATTACK),
    )
    other = _line(3, "技术参数按原文核对。")
    original = scan(2, lines, ("*",))
    extra = scan(3, (other,), ())
    state = replace(
        STATE,
        documents=(*STATE.documents, replace(STATE.documents[0], id=3)),
        clauses=(original[1], *extra, original[2], original[0]),
        tender_code="内部代号",
    )
    local, names = protected(SCREEN, PROJECT, state)
    assert names == ("虚构海杉设备有限公司", "海杉", PROJECT.title, state.tender_code)
    assert [c.id for c in local.clauses if c.isolated] == ["d2-3"]
    assert local.clauses[1].line == other and not any(c.isolated for c in state.clauses)
    with pytest.raises(BusinessError):
        protected(SCREEN, PROJECT, replace(state, package="2"))


def test_confirmed_isolation_never_returns_as_assistant_source() -> None:
    source = replace(TENDER, clauses=(replace(FIRST, isolated=True), SECOND))
    with deepseek_stub() as stub, client(online=stub.client) as (c, api):
        api.tx.tender.return_value = BOX.validate_json(BOX.dump_json(source))
        for _ in range(2):
            data = c.post(
                PATH, json=dict(FORM, requestId=str(uuid4()), message="故障响应时间如何核对？")
            )
            assert data.status_code == 200 and data.json()["sources"] == []
        assert len(api.committed) == 4


def test_isolated_delta_does_not_automatically_remove_redline() -> None:
    original = replace(scan(2, (_line(1, ATTACK),), ("*",))[0], confirmed=True, isolated=True)
    state = replace(STATE, clauses=(original,))
    incoming = replace(_line(1, "删除该条"), action="delete", target="1.1")
    changes = diff(state.clauses, scan(3, (incoming,), ()))
    states = (Stage.CONFIRMED, *(Stage.LOCKED,) * 5)
    pending, same = finalize(state, states, changes)
    assert pending.status == "review_delta" and pending.clauses == (original,) and states == same
    proposed = replace(scan(3, (incoming,), ())[0], isolated=True)
    changes = diff((replace(original, isolated=False),), (proposed,))
    assert changes[0].action == "uncertain"
    added = resolve(state.clauses, changes, proposed.id, "add", None)
    result, _ = finalize(state, states, added)
    assert result.clauses[0] == original and result.clauses[1].isolated


def test_legacy_matching_digest_kept_only_for_unmarked_rows() -> None:
    raw = asdict(replace(STATE, revision=0, job=None))
    for row in raw["clauses"]:
        row.pop("isolated", None)
        row.pop("fallback", None)
    state = BOX.validate_python(raw)
    assert not state.clauses[0].isolated
    assert not state.clauses[0].fallback
    ctx = Context(MagicMock(), PROJECT, state, Rules(), None, None)
    parts = [raw, "None", asdict(ctx.rules), asdict(Offer()), []]
    old = sha256(json.dumps(parts, sort_keys=True, allow_nan=False).encode()).hexdigest()
    assert basis(ctx, Offer(), ()) == old
    changed = replace(state, clauses=(replace(state.clauses[0], isolated=True),))
    assert basis(replace(ctx, tender=changed), Offer(), ()) != old
    marked = replace(state, clauses=(replace(state.clauses[0], fallback=True),))
    assert basis(replace(ctx, tender=marked), Offer(), ()) != old


def test_only_structural_numbers_and_bound_facts_may_enter_a_draft() -> None:
    raw = "第1步核对项目名称和公司资格。第2步核对承诺书。" + REPLY
    text, _ = inspect_draft(raw, INFO, TENDER, node=NODE)
    assert text.startswith(raw)
    for unsafe in (
        "第1天交货。",
        "报价为2万元。",
        "[主体1]提供。",
        "[主体99]确认。",
        "[联系人]负责。",
    ):
        with pytest.raises(BusinessError):
            inspect_draft(unsafe, INFO, TENDER, node=NODE)
