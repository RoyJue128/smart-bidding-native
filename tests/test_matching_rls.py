# 用隔离的合成组织验证匹配版本、定价、规则重算与资料失效。
# 既有项目、账号和生产连接不得传入。
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import Entry, Hit, Rules
from apps.api.domain.matches import (
    Decision,
    Evidence,
    Finding,
    Matches,
    Matching,
    Material,
    Offer,
    Parameter,
    Price,
)
from apps.api.domain.tenders import Tender
from apps.api.domain.workflow import Stage
from apps.api.repositories.database import Postgres, Unit
from apps.api.repositories.pricing import amounts
from scripts.dev.init_account import Account, create_account
from scripts.dev.local_stack import Stack, isolated
from tests.match_versions import run_match_versions
from tests.test_library_rls import _certificate, _index, _key, _new, _today
from tests.test_tender_rls import CONFIRMED, _project, _publish, _review

ACTIVE = (Stage.CONFIRMED, Stage.ACTIVE, *CONFIRMED[2:])


def _sample_offer() -> Offer:
    sample = Path("sample_data/bidder_profile_uav_grid_sample.json")
    profile = json.loads(sample.read_text(), parse_int=str, parse_float=str)
    raw = profile["proposed_commercial_pricing"]
    parts = raw["parts_to_whole_ratio_sample"]
    rows = tuple(
        Price(f"合成行{n}", item["qty"], item["unit_price_wan"], "whole" if n == 1 else "item")
        for n, item in enumerate(raw["line_items_summary"], 1)
    )
    assert rows[0].unit_price_wan == parts["single_fixed_dock_unit_price_wan"]
    part = Price("配件", "1", parts["single_fixed_dock_disassembled_parts_sum_wan"], "part")
    return Offer((*rows, part), (Parameter("powerW", "699"),), "1.25")


def test_sample_amounts() -> None:
    offer = _sample_offer()
    result = amounts(offer)
    assert result.total == Decimal("462") and result.parts == Decimal("52.44")
    assert result.parts / Decimal(offer.rows[0].unit_price_wan) == Decimal("1.14")
    assert result.subtotals[:-1] == tuple(map(Decimal, ("230", "54", "68", "18", "7", "45", "40")))


def test_match_schema() -> None:
    sql = Path("db/schema/08_matching.sql").read_text()
    for table in ("clause_matches", "bid_pricing_items"):
        assert f"alter table public.{table} enable row level security" in sql
    for column in (
        "qty numeric(12,2)",
        "unit_price_wan numeric(14,4)",
        "subtotal_wan numeric(14,2)",
    ):
        assert column in sql


def archive_control(stack: Stack, member: Account, project: int) -> None:
    """只将隔离栈内本组织已匹配的当前项目设为归档对照。状态不符断言失败。"""
    with Postgres(stack.database).begin(member.uid) as tx:
        current = tx.project(project, True)
        match = tx.matching(project)
        assert tx.actor.org == member.org_id and project in tx.matchable_projects()
        assert (
            match and match.status in {"ready", "confirmed"} and match.revision == current.revision
        )
        result = tx.conn.execute(
            """update public.projects set status='archived' where org_id=%s and id=%s
            and revision=%s and status in ('drafting','review')""",
            (member.org_id, project, current.revision),
        )
        assert result.rowcount == 1
        tx.log(uuid4(), "归档对照", f"项目/{project}", "成功")


def _prepare(stack: Stack, tx: Unit) -> Tender:
    initial = _publish(tx, _project(stack, tx))
    assert initial.project not in tx.matchable_projects()
    current = _review(tx, initial)
    assert tx.matching(current.project) is None and current.project in tx.matchable_projects()
    return current


def _state(tender: Tender) -> Matching:
    item = Finding("r1", tender.clauses[0].id, "redlines", "MANUAL", "red", "待核")
    choice = Decision(item.id, "deferred", "合成验收材料尚未到位")
    return Matching(
        tender.project,
        tender.revision + 1,
        0,
        tender.package,
        "ready",
        "a" * 64,
        _sample_offer(),
        (),
        (item,),
        (choice,),
    )


def _search(tx: Unit, t: Tender) -> tuple[Entry, Entry]:
    model = LocalEmbeddings()
    near, far = model.embed("关键词"), model.embed("备用")
    cert = _certificate(tx, _today(tx).isoformat(), near)
    contract = _index(tx, _new(tx, "contract"), near)
    backup = _index(tx, _new(tx), far, "备用")
    assert tx.search("asset", "关键词", near, 1) == [Hit("asset", cert.id, 1, 0)]
    for term in ("关键词", "其他"):
        hits = tx.match_search(t.project, t.revision, "asset", term, near, 1)
        assert hits == [Hit("asset", backup.id, 1, 0)]
    entry = Entry("history", "合成历史", "application/pdf")
    old = _index(tx, tx.save_entry(entry, _key(tx)), near)
    assert tx.match_search(t.project, t.revision, "history", "关键词", near, 1) == [
        Hit("history", old.id, 1, 0)
    ]
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.match_search(t.project, t.revision - 1, "all", "关键词", near, 1)
    return contract, backup


def _binding(tx: Unit, t: Tender) -> Matching:
    contract, backup = _search(tx, t)
    material = Material(contract.id, 1, "contract", "2025-01-01", "35", "合成范围")
    state = replace(_state(t), materials=(material,))
    ref = Evidence("asset", contract.id, 1, 1)
    item = replace(state.findings[0], evidence=(ref,), candidates=(replace(ref, id=backup.id),))
    for bad in (
        replace(item, anchor_id="other"),
        replace(item, candidates=(ref,)),
        replace(item, evidence=(replace(ref, revision=2),)),
        replace(item, evidence=(replace(ref, page=2),)),
    ):
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            tx.save_matching(replace(state, findings=(bad,)), ACTIVE)
        assert tx.matching(t.project) is None and tx.project(t.project).revision == t.revision
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_matching(replace(state, package="1"), ACTIVE)
    history = tx.entries("history")[0]
    source = Evidence("history", history.id, history.revision, 1)
    other = replace(item, id="r2", anchor_id="", evidence=(), candidates=(source,))
    decision = Decision("r2", "referenced_history", "", source)
    with pytest.raises(BusinessError, match="INVALID_REQUEST"):
        tx.save_matching(
            replace(state, findings=(other,), decisions=(replace(decision, source=ref),)), ACTIVE
        )
    return replace(state, findings=(item, other), decisions=(*state.decisions, decision))


def _claim_matching(tx: Unit, state: Matching) -> Matching:
    pending = tx.save_matching(replace(state, status="processing"), ACTIVE, uuid4())
    assert pending.job
    job = tx.job(pending.job)
    assert job.current and job.kind == "match_recalculate"
    tx.transition(job, "running", "处理", 5)
    tx.renew_match_job(job.id, 2)
    assert tx.job(job.id).revision == 2
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_match_job(job.id, 1)
    return pending


def _finish_matching(tx: Unit, pending: Matching) -> Matching:
    assert pending.job
    job = tx.job(pending.job, True)
    ready = tx.save_matching(replace(pending, status="ready"), ACTIVE)
    tx.transition(job, "succeeded", "完成", 100)
    assert tx.matching(ready.project) == ready
    with pytest.raises(BusinessError):
        tx.save_matching(ready, ACTIVE)
    assert tx.conn.execute(
        """select total_wan,parts_wan,omitted_wan from private.match_snapshots
        where project_id=%s and status='ready'""",
        (ready.project,),
    ).fetchone() == (Decimal("462"), Decimal("52.44"), Decimal("1.25"))
    assert tx.conn.execute(
        "select count(*) from public.bid_pricing_items where project_id=%s", (ready.project,)
    ).fetchone() == (8,)
    return ready


def _foreign(tx: Unit, state: Matching) -> None:
    assert tx.matchable_projects() == []
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.matching(state.project)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.save_matching(state, ACTIVE)
    row = tx.conn.execute(
        """select (select count(*) from private.match_snapshots),
        (select count(*) from public.clause_matches),(select count(*) from private.match_bindings),
        (select count(*) from public.bid_pricing_items)"""
    ).fetchone()
    assert row == (0, 0, 0, 0)


def _finalized(stack: Stack, tx: Unit) -> None:
    closed = _prepare(stack, tx)
    tx.conn.execute(
        """update public.project_stage_states set state='confirmed',confirmed_by=%s,
        confirmed_at=statement_timestamp() where project_id=%s""",
        (tx.actor.uid, closed.project),
    )
    assert closed.project not in tx.matchable_projects()
    abandoned = _prepare(stack, tx)
    tx.conn.execute(
        "update public.projects set status='abandoned' where id=%s", (abandoned.project,)
    )
    assert abandoned.project not in tx.matchable_projects()


def _recalculate(stack: Stack, tx: Unit, ready: Matching, archive: Matching) -> Matching:
    _finalized(stack, tx)
    fresh = _prepare(stack, tx)
    tx.conn.execute(
        "update public.projects set selected_package_name='' where id=%s", (fresh.project,)
    )
    assert fresh.project not in tx.matchable_projects()
    target = next(p.name for p in fresh.packages if p.ref == fresh.package)
    tx.conn.execute(
        """update public.projects set selected_package_name=%s,status='review'
                    where id=%s""",
        (target, fresh.project),
    )
    old = _claim_matching(tx, replace(ready, revision=ready.revision + 1, job=None))
    assert old.job
    tx.save_rules(Rules(revision=1))
    assert tx.matchable_projects() == [ready.project, fresh.project]
    assert not tx.job(old.job).current
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_match_job(old.job, 2)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_matching(replace(old, status="ready"), ACTIVE)
    tx.save_matching(replace(_state(fresh), rule_version=1), ACTIVE)
    updated = tx.save_matching(
        replace(ready, revision=old.revision + 1, rule_version=1, job=None), ACTIVE
    )
    assert (
        tx.matching(archive.project) == archive and tx.project(archive.project).status == "archived"
    )
    return updated


def run_matching_rls(stack: Stack) -> None:
    """输入本机临时栈，验证两组织、快照、并发与金额明细。失败抛异常。"""
    db = Postgres(stack.database)
    owner, other = create_account(stack), create_account(stack)
    with db.begin(owner.uid) as tx:
        assert isinstance(tx, Matches)
        current = _prepare(stack, tx)
        pending = _claim_matching(tx, _binding(tx, current))
        ready = _finish_matching(tx, pending)
        archive = tx.save_matching(_state(_prepare(stack, tx)), ACTIVE)
    archive_control(stack, owner, archive.project)
    with db.begin(other.uid) as tx:
        _foreign(tx, ready)
        foreign = tx.save_matching(_state(_prepare(stack, tx)), ACTIVE)
    with pytest.raises(BusinessError, match="STALE_VERSION"), db.begin(owner.uid) as tx:
        tx.save_rules(Rules(revision=1))
        tx.save_matching(replace(ready, revision=ready.revision + 1, rule_version=1), ACTIVE)
        tx.save_matching(replace(archive, revision=archive.revision + 1, rule_version=1), ACTIVE)
    with db.begin(owner.uid) as tx:
        assert tx.rules().revision == 0 and tx.matching(ready.project) == ready
        updated = _recalculate(stack, tx, ready, archive)
        assert tx.tender(ready.project) == replace(current, revision=updated.revision)
    with db.begin(other.uid) as tx:
        assert tx.matching(foreign.project) == foreign and tx.rules().revision == 0
    peer = create_account(stack, administrator=owner)
    run_match_versions(db, owner.uid, peer.uid, updated, ACTIVE)
    print("M4 matching RLS, deadline filter, pricing, publish, rules, archive checks passed")


if __name__ == "__main__":
    with isolated() as temporary:
        temporary.migrate()
        run_matching_rls(temporary)
