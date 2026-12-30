# 验证六阶段的访问、人工确认和复核规则。
# 不依赖页面、数据库或模型结果。
from itertools import product
from uuid import uuid4

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.records import Project
from apps.api.domain.workflow import Stage, advance, authorize, reopen
from tests.m1.fixtures import login, workbench


@pytest.mark.parametrize("index", range(6))
def test_all_predecessors_required(index: int) -> None:
    for previous in product(Stage, repeat=index):
        states = (*previous, Stage.OPEN, *((Stage.LOCKED,) * (5 - index)))
        if all(stage is Stage.CONFIRMED for stage in previous):
            authorize(states, index + 1)
        else:
            with pytest.raises(BusinessError, match="STAGE_CONFLICT"):
                authorize(states, index + 1)


def test_reopen_propagates_only_to_started_work() -> None:
    states = (
        Stage.CONFIRMED,
        Stage.CONFIRMED,
        Stage.ACTIVE,
        Stage.REVIEW,
        Stage.OPEN,
        Stage.LOCKED,
    )
    revised = reopen(states, 1)
    assert revised == (
        Stage.ACTIVE,
        Stage.REVIEW,
        Stage.REVIEW,
        Stage.REVIEW,
        Stage.LOCKED,
        Stage.LOCKED,
    )
    with pytest.raises(BusinessError):
        authorize(revised, 2)
    assert advance(revised, 1, human=True, ready=True)[1] is Stage.REVIEW
    assert advance(states, 3, human=True, ready=True)[2] is Stage.CONFIRMED


@pytest.mark.parametrize(
    ("number", "human", "ready"),
    [(0, True, True), (7, True, True), (1, False, True), (1, True, False), (6, True, True)],
)
def test_invalid_transition(number: int, human: bool, ready: bool) -> None:
    states = (Stage.OPEN,) + (Stage.LOCKED,) * 5
    with pytest.raises(BusinessError):
        advance(states, number, human=human, ready=ready)


def test_export_requires_atomic_publication() -> None:
    states = (Stage.CONFIRMED,) * 5 + (Stage.ACTIVE,)
    with pytest.raises(BusinessError):
        advance(states, 6, human=True, ready=True)
    assert advance(states, 6, human=True, ready=True, published=True) == (Stage.CONFIRMED,) * 6


@pytest.mark.parametrize("number", range(1, 7))
def test_locked_stage_denies_ui_api_url_and_assistant(number: int) -> None:
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        tx.reset_mock()
        tx.project.return_value = Project(1, "样例", 1, "drafting", 1, None, (Stage.LOCKED,) * 6)
        location = f"/projects/1/stages/{number}"
        key = uuid4()
        request = {"requestId": str(key), "revision": 1, "stage": number, "skill": "direct-export"}
        responses = (
            client.get("/api" + location),
            client.get(location),
            client.post("/api/projects/1/assistant-requests", json=request),
        )
        for response in responses:
            assert response.status_code == 409
            assert response.json()["code"] == "STAGE_CONFLICT"
            assert "前置" in response.json()["message"]
        tx.log.assert_any_call(key, "请求助手", "项目/1", "已拒绝")
        tx.enqueue.assert_not_called()
        tx.receipt.assert_not_called()


def test_open_stage_never_grants_an_unavailable_skill() -> None:
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        states = (Stage.ACTIVE,) + (Stage.LOCKED,) * 5
        tx.project.return_value = Project(1, "样例", 1, "drafting", 1, None, states)
        assert client.get("/api/projects/1/stages/1").status_code == 200
        request = {"requestId": str(uuid4()), "revision": 1, "stage": 1, "skill": "direct-export"}
        denied = client.post("/api/projects/1/assistant-requests", json=request)
        assert denied.status_code == 403 and denied.json()["code"] == "FORBIDDEN"
        tx.enqueue.assert_not_called()
