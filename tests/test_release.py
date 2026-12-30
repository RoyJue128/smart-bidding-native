# 定稿的原子顺序和候选单对象删除回归。只用合成事务与本机传输替身。
# 不连接数据库或私桶，真实任务租约与对象隔离由本机集成验证。
from dataclasses import replace
from typing import Protocol
from unittest.mock import MagicMock, call, patch
from uuid import UUID, uuid4

import pytest

from apps.api.clients.storage import SupabaseStorage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Artifact
from apps.api.domain.library import Storage
from apps.api.domain.operations import JobOwners
from apps.api.domain.records import Database, Job, Project
from apps.api.domain.review import EXPORT, Publication, Report, Reviews
from apps.api.domain.workflow import Actor, Stage
from apps.api.services import review_state, review_tasks
from apps.api.services.uploads import WORD

ACTOR = Actor(UUID(int=2), 1, "本机")
STAGES = (Stage.CONFIRMED,) * 6
JOB = Job(15, 1, 5, EXPORT, "running", 10, "复核", False, True)


class _Unit(Reviews, JobOwners, Protocol):
    """将本轮要用的领域端口组合为测试事务。"""


@pytest.mark.parametrize("failure", ["", "transition", "audit", "readback"])
def test_release_order(failure: str) -> None:
    db = MagicMock(spec=Database)
    tx = MagicMock(spec=_Unit)
    db.begin.return_value.__enter__.return_value = tx
    tx.actor = ACTOR
    tx.job.return_value = JOB
    tx.job_owner.return_value = ACTOR
    tx.project.return_value = Project(1, "合成", 4, "review", 6, None, STAGES)
    current = Report(1, 3, "2", "a" * 64, "b" * 64, "exporting", 14, formats=("docx",), job=JOB.id)
    claim = review_tasks.Claim(JOB.id, JOB.revision, ACTOR, current)
    file = Publication("docx", Artifact(f"orgs/1/{uuid4().hex}", "c" * 64, 6))
    candidate = replace(current, status="published", files=(file,))
    ctx = MagicMock(spec=review_state.Context)
    ctx.unit = tx
    ctx.frozen = MagicMock()
    ctx.frozen.states = (*STAGES[:5], Stage.ACTIVE)
    saved = replace(candidate, snapshot=42)
    tx.save_review.return_value = saved
    if failure == "transition":
        tx.transition.side_effect = BusinessError(Code.JOB)
    if failure == "audit":
        tx.log.side_effect = BusinessError(Code.OFFLINE)

    def read(_: int) -> Report:
        if not tx.transition.called or not tx.log.called:
            raise BusinessError(Code.STALE)
        return current if failure == "readback" else saved

    tx.review.side_effect = read
    with patch.object(review_state, "job_input", return_value=(ctx, current)):
        if failure:
            with pytest.raises(BusinessError):
                review_tasks.persist(db, claim, candidate)
            assert db.begin.return_value.__exit__.call_args.args[0] is BusinessError
        else:
            review_tasks.persist(db, claim, candidate)
    sequence = ["save_review", "transition", "log", "review"]
    stop = {"transition": 2, "audit": 3}.get(failure, 4)
    assert [call[0] for call in tx.method_calls if call[0] in sequence] == sequence[:stop]
    tx.transition.assert_called_once_with(JOB, "succeeded", "发布正式定稿", 100)
    if stop == 4:
        tx.review.assert_called_once_with(1)


def test_delete_has_no_json_body_or_type_and_put_is_unchanged() -> None:
    key = f"orgs/1/{uuid4().hex}"
    storage = SupabaseStorage("http://127.0.0.1:8123", uuid4().hex)
    with patch("apps.api.clients.storage.HTTPConnection") as adapter:
        connection = adapter.return_value
        connection.getresponse.return_value.status = 200
        storage.put(ACTOR, key, b"test", WORD)
        method, path, body, headers = connection.request.call_args.args
        assert method == "POST" and body == b"test" and headers.get("Content-Type") == WORD
        storage.discard(ACTOR, key)
        method, target, data, sent = connection.request.call_args.args
        assert method == "DELETE" and target == path and data is None
        assert "Content-Type" not in sent and set(sent) == {"Authorization"}
        with pytest.raises(BusinessError) as error:
            storage.discard(replace(ACTOR, org=2), key)
        assert error.value.code == Code.DENIED and connection.request.call_count == 2
        connection.getresponse.return_value.status = 400
        with pytest.raises(BusinessError) as rejected:
            storage.discard(ACTOR, key)
        assert rejected.value.code == Code.OFFLINE


def test_cleanup_keeps_primary_failure_and_attempts_both_candidates() -> None:
    db = MagicMock(spec=Database)
    storage = MagicMock(spec=Storage)
    tools = review_tasks.Tools(storage, None, None, None, None)
    storage.discard.side_effect = [BusinessError(Code.OFFLINE), None]
    claim = review_tasks.Claim(JOB.id, JOB.revision, ACTOR, MagicMock(spec=Report))
    keys = [uuid4().hex, uuid4().hex]
    cause = BusinessError(Code.EXPORT)

    def fail(
        _db: Database, _claim: review_tasks.Claim, _tools: review_tasks.Tools, pending: list[str]
    ) -> None:
        pending.extend(keys)
        raise cause

    with (
        patch.object(review_tasks, "_execute", side_effect=fail),
        patch.object(review_tasks, "persist") as persist,
        pytest.raises(BusinessError) as error,
    ):
        review_tasks._run(db, claim, tools)
    assert error.value is cause
    persist.assert_called_once_with(db, claim, None)
    assert storage.discard.call_args_list == [call(ACTOR, key) for key in keys]
