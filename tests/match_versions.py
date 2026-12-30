# 仅供临时实库夹具调用。验证同版竞争、实际到期时刻和旧材料的在途任务。
# 仅使用本轮创建的合成资料，断言输出不包含凭据、原件或向量。
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import UUID, uuid4

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Matching
from apps.api.domain.workflow import States
from apps.api.repositories.database import Postgres, Unit


def _edit(db: Postgres, uid: UUID, state: Matching, states: States) -> Matching:
    blocked = Barrier(2)

    def submit(amount: str) -> bool:
        try:
            with db.begin(uid) as tx:
                assert tx.matching(state.project) == state
                blocked.wait(timeout=10)
                offer = replace(state.offer, omitted_wan=amount)
                tx.save_matching(replace(state, revision=state.revision + 1, offer=offer), states)
            return True
        except BusinessError as exc:
            assert exc.code == Code.STALE
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, ("1.00", "2.00"))) == [False, True]
    with db.begin(uid) as tx:
        winner = tx.matching(state.project)
        assert winner and winner.offer.omitted_wan in {"1.00", "2.00"}
        assert winner.revision == state.revision + 1
        return winner


def _request(tx: Unit, state: Matching, states: States) -> Matching:
    request = uuid4()
    assert tx.before(request, state.basis) is None
    pending = tx.save_matching(
        replace(state, status="processing", revision=state.revision + 1), states, request
    )
    assert pending.job
    tx.receipt(request, state.basis, {"job": pending.job})
    assert tx.before(request, state.basis) == {"job": pending.job}
    with pytest.raises(BusinessError, match="REQUEST_CONFLICT"):
        tx.before(request, "b" * 64)
    tx.transition(tx.job(pending.job), "running", "处理", 10)
    return pending


def _expired(db: Postgres, uid: UUID, state: Matching, states: States) -> None:
    assert state.job
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(uid) as tx:
        claim = tx.job(state.job, True)
        tx.save_matching(replace(state, status="ready"), states)
        # 只在合成库将到期点移到发布前，验证最后一次时钟复核也能撤回业务写入。
        tx.conn.execute(
            "update public.async_jobs set lease_until=clock_timestamp() where id=%s", (state.job,)
        )
        tx.transition(claim, "succeeded", "完成", 100)
    with db.begin(uid) as tx:
        assert tx.matching(state.project) == state
        assert tx.job(state.job).status == "running"


def _replace_source(tx: Unit, state: Matching, states: States) -> None:
    assert state.job
    ref = state.materials[0]
    entry = tx.entry("asset", ref.id)
    tx.save_entry(replace(entry, revision=entry.revision + 1), f"orgs/{tx.actor.org}/{uuid4().hex}")
    assert not tx.job(state.job).current
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_match_job(state.job, 5)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.save_matching(replace(state, status="ready"), states)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_matching(
            replace(state, revision=state.revision + 1, status="ready", job=None), states
        )
    assert tx.matching(state.project) == state


def run_match_versions(
    db: Postgres, uid: UUID, peer: UUID, state: Matching, states: States
) -> None:
    """输入临时数据库、两个同组织账号和当前快照。验证锁、回执、撤销和换版，失败抛异常。"""
    winner = _edit(db, uid, state, states)
    with db.begin(uid) as tx:
        pending = _request(tx, winner, states)
    assert pending.job
    with db.begin(peer) as tx:
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_match_job(pending.job, 2)
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.save_matching(replace(pending, status="ready"), states)
    _expired(db, uid, pending, states)
    with db.begin(uid) as tx:
        tx.transition(tx.job(pending.job), "cancelled", "取消", 10)
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_match_job(pending.job, 2)
        tx.transition(tx.job(pending.job), "queued", "等待", 0)
        tx.transition(tx.job(pending.job), "running", "处理", 10)
        tx.renew_match_job(pending.job, 5)
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_match_job(pending.job, 2)
        _replace_source(tx, pending, states)
