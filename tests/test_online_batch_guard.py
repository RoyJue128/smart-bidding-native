"""在业务入口区分已闭账的无效建议与未获准发送。
只使用进程内虚构主体和回环替身，保留直接调用的错误语义。
"""

from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import FastAPI

from apps.api.clients.offline import OfflineAdvisor
from apps.api.domain.authoring import Proposal
from apps.api.domain.errors import BusinessError
from apps.api.domain.planning import _valid
from apps.api.services.match_tasks import _advise
from apps.api.services.skill_calls import Advice
from tests.deepseek_stub import deepseek_stub
from tests.test_online_service import FORM, PATH, client
from tests.test_online_service_gate import RED, task


def test_question_requires_online_screening_before_sending() -> None:
    with deepseek_stub() as stub, client(online=stub.client) as (c, api):
        assert isinstance(c.app, FastAPI)
        c.app.state.screening = None
        response = c.post(PATH, json=dict(FORM, requestId=str(uuid4())))
        assert response.status_code == 503
        assert stub.attempts == 0 and api.committed == []


@pytest.mark.parametrize("deviation", [True, False])
def test_rejected_advice_uses_only_corresponding_local_rule(deviation: bool) -> None:
    problem = replace(RED, rule="POWER", missing=("powerW",)) if deviation else RED
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        stub.body = b"{}"
        assert _advise(problem, Advice(run, OfflineAdvisor(), 1)) == _advise(
            problem, OfflineAdvisor()
        )
        assert [entry[4] for entry in api.committed] == ["started", "rejected"]
        assert api.tx.log.call_args.args[3] == "转本机规则"
        assert stub.attempts == 1


@pytest.mark.parametrize("title", ["CA 数字证书，签章（复核）", "统一日期格式与交付文件"])
def test_natural_heading_keeps_business_punctuation_and_words(title: str) -> None:
    _valid(Proposal("n1", "r1", title), {"r1": "r1"})


@pytest.mark.parametrize(
    "title", ["承诺三日到场", "已通过审核[主体1]", "报价为200元", "保修期三年"]
)
def test_heading_does_not_invent_quantities_or_claims(title: str) -> None:
    with pytest.raises(BusinessError):
        _valid(Proposal("n1", "r1", title), {"r1": "r1"})
