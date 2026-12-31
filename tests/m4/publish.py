"""在临时实库核对项目、任务、报价和证据快照的同版边界。
受控归档用于模拟排队后的状态变化，独立于真实定稿流程。
"""

from collections import Counter
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.matches import Matching
from apps.api.repositories.database import Postgres, Unit
from scripts.dev.init_account import create_account
from scripts.dev.local_stack import Stack
from tests.m2.service import Group
from tests.m4.materials import quote_rows
from tests.m4.wire import Match, Source
from tests.test_matching_rls import ACTIVE, _claim_matching, _finish_matching, _prepare, _state


def _late_archive(stack: Stack, db: Postgres) -> None:
    owner = create_account(stack)
    with db.begin(owner.uid) as tx:
        state = replace(_state(_prepare(stack, tx)), status="processing")
        queued = tx.save_matching(state, ACTIVE, uuid4())
        assert queued.job and tx.job(queued.job).status == "queued"
    with db.begin(owner.uid) as tx:
        project = tx.project(queued.project, True)
        assert project.revision == queued.revision
        result = tx.conn.execute(
            """update public.projects set status='archived' where org_id=%s and id=%s
            and revision=%s and status in ('drafting','review')""",
            (owner.org_id, queued.project, queued.revision),
        )
        assert result.rowcount == 1
        tx.log(uuid4(), "排队后归档对照", f"项目/{queued.project}", "成功")
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(owner.uid) as tx:
        job = tx.job(queued.job, True)
        assert not job.current
        tx.transition(job, "running", "处理", 5)
    with pytest.raises(BusinessError, match="STALE_VERSION"), db.begin(owner.uid) as tx:
        tx.save_matching(replace(queued, status="ready"), ACTIVE)
    with db.begin(owner.uid) as tx:
        assert tx.project(queued.project).status == "archived"
        assert queued.project not in tx.matchable_projects()
        assert tx.matching(queued.project) == queued and tx.job(queued.job).status == "queued"


def _no_result(tx: Unit, pending: Matching) -> None:
    assert pending.job and tx.job(pending.job).status == "running"
    assert tx.matching(pending.project) == pending
    assert tx.conn.execute(
        """select status from private.match_snapshots
           where org_id=%s and project_id=%s and revision=%s""",
        (tx.actor.org, pending.project, pending.revision),
    ).fetchall() == [("processing",)]


def publishing(stack: Stack) -> None:
    """先写完成快照再故意用旧领取版本推进任务，核对回滚后只有有效领取者能发布。"""
    db = Postgres(stack.database)
    owner = create_account(stack)
    with db.begin(owner.uid) as tx:
        pending = _claim_matching(tx, _state(_prepare(stack, tx)))
        assert pending.job
    with db.begin(owner.uid) as tx:
        job = tx.job(pending.job, True)
        ready = tx.save_matching(replace(pending, status="ready"), ACTIVE)
        assert tx.matching(ready.project) == ready
        # 即便事务内部捕获冲突，过期领取版本写入的结果也必须一并撤回。
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.transition(replace(job, revision=job.revision - 1), "succeeded", "完成", 100)
    with db.begin(owner.uid) as tx:
        _no_result(tx, pending)
        saved = _finish_matching(tx, pending)
    with db.begin(owner.uid) as tx:
        assert tx.matching(saved.project) == saved and tx.job(pending.job).status == "succeeded"
    _late_archive(stack, db)


def _source_ids(ref: Source) -> tuple[int | None, int | None]:
    return (ref.id, None) if ref.kind == "asset" else (None, ref.id)


def _bindings(tx: Unit, match: Match, snapshot: int) -> None:
    rows = tx.conn.execute(
        """select usage,finding_ref,asset_id,history_id,source_version,page_no
           from private.match_bindings where org_id=%s and project_id=%s and snapshot_id=%s""",
        (tx.actor.org, match.id, snapshot),
    ).fetchall()
    expected: list[tuple[object, ...]] = [
        ("material", "", source["id"], None, source["revision"], None) for source in match.materials
    ]
    assert expected and not match.decisions
    for finding in match.findings:
        for usage, sources in (("evidence", finding.evidence), ("candidate", finding.candidates)):
            for ref in sources:
                expected.append((usage, finding.id, *_source_ids(ref), ref.revision, ref.page))
    assert len(expected) > len(match.materials)
    assert Counter(rows) == Counter(expected)


def same_version(group: Group, item: Match) -> None:
    """从同组织另一成员核对同一版本两次状态、唯一报价明细和当前证据。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        args = (tx.actor.org, item.id, item.revision)
        snapshots = tx.conn.execute(
            """select id,status,job_id,total_wan,parts_wan from private.match_snapshots
               where org_id=%s and project_id=%s and revision=%s order by id""",
            args,
        ).fetchall()
        assert item.job and tx.job(item.job).status == "succeeded"
        assert [row[1:] for row in snapshots] == [
            (status, item.job, Decimal("462.00"), Decimal("52.44"))
            for status in ("processing", "ready")
        ]
        key = snapshots[-1][0]
        assert type(key) is int
        _bindings(tx, item, key)
        rows = tx.conn.execute(
            """select line_no,item_name,qty,unit_price_wan,subtotal_wan,role
               from public.bid_pricing_items where org_id=%s and project_id=%s and revision=%s
               order by line_no""",
            args,
        ).fetchall()
        expected = ("230", "54", "68", "18", "7", "45", "40", "52.44")
        assert len(rows) == len(expected)
        for number, (line, amount) in enumerate(zip(quote_rows(), expected, strict=True), 1):
            name, qty, price, role = line
            assert rows[number - 1] == (
                number,
                name,
                Decimal(qty),
                Decimal(price),
                Decimal(amount),
                role,
            )
