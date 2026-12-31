"""真实工作台和受控回环之间的语义对照。问答与章节只读合成授权输入。
记录只查用途、批次和状态，不保存载荷，未确认的候选和独立建议不能改动人工结论。
"""

import json
from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from apps.api.clients.offline import OfflineAdvisor, OfflineAuthor, OfflineExtractor
from apps.api.domain.authoring import Section
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import Entry, FieldValue
from apps.api.domain.matches import Evidence, Matching, Material, Offer, Parameter
from apps.api.domain.skill_points import chapter, gap
from apps.api.domain.tenders import Split
from apps.api.domain.workflow import Stage
from apps.api.domain.writing import brief, inspect_draft, suggestion
from apps.api.services.match_tasks import _advise
from apps.api.services.skill_calls import Advice, Chapters, Writing
from apps.api.services.tender_state import Inputs
from apps.api.services.tender_tasks import Claim, _process
from tests.deepseek_semantic_stub import semantic_stub
from tests.deepseek_stub import deepseek_stub
from tests.test_online_service import FORM, LINE, PATH, PROJECT, STATE, client
from tests.test_online_service_gate import JOB, RED, task
from tests.test_online_service_semantics import FIRST, NODE, REPLY, SECOND, TENDER
from tests.test_online_tender_scope import SCREEN

MATCHED = Matching(1, 7, 0, "1", "confirmed", "")
DRAFT = replace(JOB, kind="chapter_draft")


def test_question_direction_and_current_source_change_reply() -> None:
    with semantic_stub() as stub, client(online=stub.client) as (c, api):
        for direction, word in (("上调", "限价"), ("下调", "成本")):
            body = dict(FORM, requestId=str(uuid4()), message=f"报价{direction}后如何核对？")
            result = c.post(PATH, json=body)
            assert result.status_code == 200 and word in result.json()["answer"]
            assert not result.json()["sources"]
        for op, word in (("允许", "证明材料"), ("不允许", "禁令")):
            clause = replace(SECOND, text=f"{op}分包")
            api.tx.tender.return_value = replace(TENDER, clauses=(FIRST, clause))
            result = c.post(PATH, json=dict(FORM, requestId=str(uuid4()), message="是否允许分包？"))
            assert result.status_code == 200 and word in result.json()["answer"]
            assert [r["anchorId"] for r in result.json()["sources"]] == [clause.id]
        assert stub.authenticated == 4 and len(api.committed) == 8


def test_authorized_chapter_batches_keep_ref_and_unconfirmed_new_candidates() -> None:
    sizes: list[int] = []

    def check(raw: bytes) -> bool:
        request = json.loads(json.loads(raw)["messages"][1]["content"])
        facts = request["data"]["facts"]
        sizes.append(len(facts))
        return all(item["sentence"] == "培训须分组开展" for item in facts)

    with semantic_stub(check=check) as stub:
        run, api = task(stub.client, job=replace(JOB, kind="tender_package"), stage=1)
        project = replace(PROJECT, states=(Stage.LOCKED,) * 6)
        state = replace(STATE, status="decomposing", clauses=())
        claim = Claim(4, 9, project, state, ())
        args = Inputs(MagicMock(), None, None, Chapters(run, OfflineExtractor()), screening=SCREEN)
        lines = tuple(replace(LINE, ref=str(i), text="培训须分组开展") for i in range(1, 130))
        other = replace(LINE, ref="130", package="2", text="培训不得分组开展")
        result, _ = _process(claim, args, Split(2, STATE.packages, (*lines, other)))
        assert [c.line for c in result.clauses] == list(lines)
        assert all(
            c.table == "supply" and c.section == "sec-11" and c.source == "ai"
            for c in result.clauses
        )
        assert all(
            c.confidence is None and not c.confirmed and c.risk == "amber" for c in result.clauses
        )
        assert sizes == [40, 40, 40, 9] and stub.authenticated == 4
        assert [r[4] for r in api.committed] == ["started", "succeeded"] * 4
        assert len({r[0] for r in api.committed}) == 4
        pairs = zip(api.committed[::2], api.committed[1::2], strict=True)
        for batch, (start, end) in enumerate(pairs, 1):
            assert start[:4] == end[:4] and start[5] == end[5]
            assert start[3] == f"v7:s1:j4:l9:d2:p1:b{batch}"


@pytest.mark.parametrize("title, word", [("培训方案", "演练"), ("巡检方案", "维护人员")])
@pytest.mark.parametrize("proof", ["合同", "检测报告"])
def test_chapter_goal_and_exact_page_evidence_drive_draft(
    title: str, word: str, proof: str
) -> None:
    human = Section("n1", 1, "人工文字")
    with semantic_stub() as stub:
        run, _ = task(stub.client, job=DRAFT, stage=4)
        contract = proof == "合同"
        material = (
            Material(8, 1, "contract", "2024-06-01", "220", "机巢销售")
            if contract
            else Material(8, 1, "compatProof")
        )
        entry = Entry(
            "asset",
            "合成材料",
            "application/pdf",
            id=8,
            pages=1,
            status="ready",
            category="contract" if contract else "product",
            fields=(
                FieldValue(
                    "code" if contract else "parameters",
                    "合成" if contract else "兼容检测报告",
                    "100",
                    1,
                ),
            ),
        )
        node = replace(NODE, title=title, assets=(Evidence("asset", 8, 1, 1),))
        state = replace(MATCHED, materials=(material,))
        info = brief(node, state, ())
        points = chapter(node, TENDER, state, {8: entry})
        writer = Writing(run, OfflineAuthor(), points=points)
        text, issues = inspect_draft(writer.draft(info), info, TENDER, node=node)
        result = suggestion(human, text, (), issues, writer.scan(issues))
        assert word in result.draft and proof in result.draft
        assert result.human == human.human and not result.confirmed


@pytest.mark.parametrize(
    "value",
    [
        REPLY,
        "招标要求：故障响应时间不超过3小时。",
        "招标要求：故障响应时间不少于2小时。",
        "招标要求：故障响应时间不超过120分钟。",
        "我方承诺故障响应时间不超过2小时。",
    ],
)
def test_actual_adapter_revokes_mixed_or_unsupported_numbers(value: str) -> None:
    with deepseek_stub() as stub:
        stub.content = json.dumps({"text": value})
        run, api = task(stub.client, job=DRAFT, stage=4)
        writer = Writing(run, OfflineAuthor(), points=chapter(NODE, TENDER, MATCHED))
        info = brief(NODE, MATCHED, ())
        if value == REPLY:
            text, issues = inspect_draft(writer.draft(info), info, TENDER, node=NODE)
            assert text.startswith(REPLY) and issues and api.committed[-1][4] == "succeeded"
        else:
            with pytest.raises(BusinessError):
                writer.draft(info)
            assert api.committed[-1][4] == "rejected"
        assert stub.attempts == 1


def test_different_measurements_change_advice_not_judgment() -> None:
    with semantic_stub() as stub:
        run, _ = task(stub.client)
        for rule, key, value, word in (
            ("POWER", "powerW", "680", "功率"),
            ("WIND", "windMs", "12.5", "抗风"),
        ):
            state = replace(MATCHED, offer=Offer(parameters=(Parameter(key, value),)))
            finding = replace(RED, rule=rule, anchor_id=FIRST.id, missing=(key,))
            points = gap(TENDER, state, finding)
            assert word in _advise(finding, Advice(run, OfflineAdvisor(), 1, points))
            assert finding.risk == "red" and not finding.advice
