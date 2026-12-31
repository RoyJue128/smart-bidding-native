# 在不依赖服务进程的条件下验证取消、恢复及迟到写入。
# 不替代事务、实库与界面续接验收。
from dataclasses import replace
from uuid import uuid4

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.records import Job
from apps.api.services.jobs import check_job, publishable
from tests.m1.fixtures import login, workbench

ACTIVE = Job(1, 1, 2, "project_init", "running", 50, "检查", False, True)


def test_publication() -> None:
    assert publishable(ACTIVE, 2)
    assert not publishable(ACTIVE, 1)
    for field in (
        replace(ACTIVE, expired=True),
        replace(ACTIVE, current=False),
        replace(ACTIVE, status="cancelled"),
        replace(ACTIVE, status="succeeded"),
    ):
        assert not publishable(field, 2)


@pytest.mark.parametrize("retry", [True, False])
def test_old_revision(retry: bool) -> None:
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        check_job(ACTIVE, 1, retry)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        check_job(replace(ACTIVE, current=False), 2, retry)


def test_manual_recovery() -> None:
    check_job(ACTIVE, 2, False)
    check_job(replace(ACTIVE, expired=True), 2, True)
    for state in ("cancelled", "failed"):
        check_job(replace(ACTIVE, status=state), 2, True)
    for state in ("succeeded", "queued", "running"):
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            check_job(replace(ACTIVE, status=state), 2, True)


def test_cancellation_replay_never_advances_twice() -> None:
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        tx.reset_mock()
        tx.job.return_value = ACTIVE
        request = uuid4()
        form = {"requestId": str(request), "revision": 2}
        endpoint = "/api/jobs/1/cancellations"
        first = client.post(endpoint, json=form)
        assert first.status_code == 200 and first.json() == {"id": 1, "revision": 3}
        tx.before.return_value = first.json()
        replay = client.post(endpoint, json=form)
        assert replay.status_code == 200 and replay.json() == first.json()
        tx.transition.assert_called_once_with(ACTIVE, "cancelled", "已取消", 50)
        tx.log.assert_called_once_with(request, "取消任务", "任务/1", "成功")
        tx.receipt.assert_called_once()


@pytest.mark.parametrize("action", ["retries", "cancellations"])
def test_older_request_cannot_change_or_restart_current_job(action: str) -> None:
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        tx.job.return_value = ACTIVE
        response = client.post(
            f"/api/jobs/1/{action}", json={"requestId": str(uuid4()), "revision": 1}
        )
        assert response.status_code == 409 and response.json()["code"] == "STALE_VERSION"
        tx.transition.assert_not_called()
        tx.receipt.assert_not_called()
