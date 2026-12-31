"""用受控回环核对物理批、短项目词和业务序号边界。
替身只保存统计，原件与账目在进程内按合成快照核验。
"""

import json
from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from apps.api.clients.offline import OfflineExtractor
from apps.api.domain.authoring import Proposal
from apps.api.domain.errors import BusinessError
from apps.api.domain.planning import _valid
from apps.api.domain.tenders import Split
from apps.api.domain.workflow import Stage
from apps.api.domain.writing import inspect_draft
from apps.api.services.skill_calls import Chapters
from apps.api.services.tender_state import Inputs
from apps.api.services.tender_tasks import Claim, _process
from tests import deepseek_batch_stub
from tests.deepseek_stub import deepseek_stub
from tests.test_online_batch_retry import TERM
from tests.test_online_service import FORM, PATH, PROJECT, STATE, client
from tests.test_online_service_gate import JOB, task
from tests.test_online_service_semantics import INFO, NODE, TENDER
from tests.test_online_tender_retry import ATTACK, _done, _line, _retry, fixture
from tests.test_online_tender_scope import SCREEN


@pytest.mark.parametrize("variant", ["length", "truncated", "rejected"])
def test_only_original_refs_in_bad_batch_are_flagged(variant: str) -> None:
    lines = tuple(_line(i, TERM) for i in range(1, 82))
    separate = (_line(82, ATTACK), _line(83, TERM, package="2"))
    with deepseek_batch_stub.batch_stub(("normal", variant, "gzip")) as stub:
        run, api = task(stub.client, job=replace(JOB, kind="tender_package"), stage=1)
        project = replace(PROJECT, states=(Stage.LOCKED,) * 6)
        state = replace(STATE, status="decomposing", clauses=())
        claim = Claim(4, 9, project, state, ())
        args = Inputs(MagicMock(), None, None, Chapters(run, OfflineExtractor()), screening=SCREEN)
        result, _ = _process(claim, args, Split(2, state.packages, (*lines, *separate)))
        assert stub.sizes == [40, 40, 1] and all(stub.identity)
        assert [r[4] for r in api.committed[1::2]] == ["succeeded", "rejected", "succeeded"]
        assert len(result.clauses) == 82 and result.clauses[-1].isolated
        assert [r.line for r in result.clauses if r.fallback] == list(lines[40:80])
        assert all(r.source == "ai" for r in (*result.clauses[:40], result.clauses[80]))
        assert not any(r.confirmed for r in result.clauses)


@pytest.mark.parametrize("overlap,expected", [(False, 200), (True, 422)])
def test_project_term_boundary_never_overrides_protected_name(overlap: bool, expected: int) -> None:
    with deepseek_stub() as stub, client(online=stub.client) as (c, api):
        api.tx.project.return_value = replace(PROJECT, title="核对")
        if overlap:
            row = STATE.clauses[0]
            text = "招标人：虚构远山装备有限公司（以下简称核对）"
            api.tx.tender.return_value = replace(
                STATE, clauses=(replace(row, text=text, line=replace(row.line, text=text)),)
            )
        stub.content = json.dumps({"text": "请核对文件要求。"})
        response = c.post(PATH, json=dict(FORM, requestId=str(uuid4())))
        assert response.status_code == expected
        assert [r[4] for r in api.committed] == ["started", "rejected" if overlap else "succeeded"]
        assert not any(log.args[-1] == "转本机规则" for log in api.tx.log.call_args_list)


@pytest.mark.parametrize(
    "title", ["【培训】巡检、交付与验收", "（1） CA 数字证书：签章、复核", "核对“进场”条件？"]
)
def test_heading_allows_structural_marks_without_rewriting(title: str) -> None:
    _valid(Proposal("n1", "r1", title), {"r1": "root"})
    text, _ = inspect_draft(title, INFO, TENDER, node=NODE)
    assert text.startswith(title)


@pytest.mark.parametrize(
    "text",
    [
        "（1）万元",
        "（1）天内恢复",
        "2.5万元",
        "1.年内完成",
        "限价：（2）元",
        "三日期限",
        "质保期三年",
        "利率为五％",
    ],
)
def test_structural_marks_never_hide_real_quantity(text: str) -> None:
    with pytest.raises(BusinessError):
        inspect_draft(text, INFO, TENDER, node=NODE)


def test_one_invalid_suggestion_neither_erases_local_nor_rejects_neighbor() -> None:
    lines = (_line(1, TERM), _line(2, TERM))
    with fixture(lines) as (c, stub, api):

        def response(raw: bytes) -> bool:
            facts = json.loads(json.loads(raw)["messages"][1]["content"])["data"]["facts"]
            stub.content = json.dumps(
                {
                    "candidates": [
                        {"ref": item["ref"], "cue": item["cue"], "confidence": score}
                        for item, score in zip(facts, ("999.00", "61.00"), strict=True)
                    ]
                }
            )
            return True

        stub.inspect = response
        _retry(c)
        _done(c)
        rows = api.tx.tender.return_value.clauses
        assert tuple(r.line for r in rows) == lines
        assert [r.confidence for r in rows] == ["80.00", "61.00"]
        assert all(r.table == "supply" and not r.confirmed and not r.fallback for r in rows)
        assert stub.attempts == 1 and api.committed[-1][4] == "succeeded"
