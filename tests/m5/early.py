"""沿正式补遗、报价和规则入口观测前两阶段生效时点。
将有歧义的补遗和等价重算分别留作反例，不以局部状态计算推断业务发布。
"""

from decimal import Decimal

from apps.api.repositories.database import Unit
from tests.m2.materials import pdf
from tests.m2.rules import _form, _rules, _save
from tests.m2.service import Group
from tests.m2.wire import Change
from tests.m3.projects import locked
from tests.m3.review import _issue
from tests.m3.wire import State, tables, upload
from tests.m4.decisions import _advance, _resolve_limit
from tests.m4.prices import offer, save
from tests.m4.wire import Match, fetch, project, recalculate
from tests.m5.materials import CHANGED, altered
from tests.m5.prepare import Start


def _states(group: Group, item: State | Match, expected: list[str]) -> State:
    assert item.states == expected
    with group.db.begin(group.peer_uid) as tx:
        current = tx.project(item.id)
        assert current.revision == item.revision and list(current.states) == expected
    actual = tables(group.peer, item)
    assert actual.states == expected
    return actual


def _notice(group: Group) -> None:
    client = group.first
    first = project(client, "同号条款补遗生效对照", future=True)
    prior = _states(group, first, ["confirmed", "not_started", *(["locked"] * 4)])
    file = pdf("change", ("第五章 供货要求", "第2.5条修改为最高投标限价450万元"))
    _, pending = _issue(client, prior, upload(file, prior.revision))
    held = _states(group, pending, prior.states)
    assert held.rows == prior.rows and held.status == "review_delta"
    result = _resolve_limit(client, prior, held)
    changed = _states(group, result, ["in_progress", *(["needs_review"] * 5)])
    assert changed.changes[0].before == prior.one("488万元")
    assert not changed.one("450万元").confirmed
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        for snap, clause in (
            (prior, prior.one("488万元")),
            (held, held.one("488万元")),
            (changed, changed.one("450万元")),
        ):
            row = tx.conn.execute(
                """select s.phase,s.states,c.confirmed,c.doc_id from private.tender_snapshots s
                   join private.tender_members m on (m.org_id,m.project_id,m.snapshot_id)
                     =(s.org_id,s.project_id,s.id)
                   join public.tender_clauses c on (c.org_id,c.project_id,c.id)
                     =(s.org_id,s.project_id,m.clause_id)
                   where s.org_id=%s and s.project_id=%s and s.revision=%s
                     and s.phase=%s and c.clause_ref=%s""",
                (tx.actor.org, snap.id, snap.revision, snap.status, clause.id),
            ).fetchall()
            assert row == [(snap.status, snap.states, clause.confirmed, clause.document)]
    for stage in range(2, 7):
        locked(group.peer, changed, stage)


def _equivalent(group: Group, item: Match) -> Match:
    # 证书远离临期区间。改变预警天数实际重算，结果和裁决应相同。
    rules = _rules(group.first)
    form = _form(rules, rules.certWarnDays + 1, rules.limitWarnPct)
    _save(group.first, form, rules.revision + 1)
    now = fetch(group.peer, Change(id=item.id, revision=item.revision + 1))
    assert now.ruleVersion == rules.revision + 1 and now.status == item.status == "confirmed"
    assert now.offer == item.offer and now.totals == item.totals and now.decisions == item.decisions
    assert [(r.id, r.risk, r.evidence) for r in now.findings] == [
        (r.id, r.risk, r.evidence) for r in item.findings
    ]
    _states(group, now, item.states)
    return now


def early(group: Group, start: Start) -> None:
    """两个项目分别验证阶段一人工生效和阶段二实际改价，未开始和锁定下游均应标黄。"""
    _notice(group)
    new = project(group.first, "首次报价及等价规则重算", future=True)
    initial = save(group.first, new, offer())
    _states(group, initial, ["confirmed", "in_progress", *(["locked"] * 4)])
    ready = recalculate(group.first, initial, materials=start.matched.materials, confirmed=True)
    approved = _advance(group, ready)
    _states(group, approved, ["confirmed", "confirmed", "not_started", *(["locked"] * 3)])
    same = _equivalent(group, approved)
    reopened = save(group.first, same, offer())
    assert reopened.offer == same.offer and reopened.totals == same.totals
    ordinary = _states(group, reopened, ["confirmed", "in_progress", *(["locked"] * 4)])
    for stage in range(3, 7):
        locked(group.peer, ordinary, stage)
    reconfirmed = _advance(group, reopened)
    _states(group, reconfirmed, approved.states)
    updated = save(group.first, reconfirmed, offer(*altered()))
    assert same.totals.totalWan == "462.00" and updated.totals.totalWan == CHANGED
    state = _states(group, updated, ["confirmed", "in_progress", *(["needs_review"] * 4)])
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        items = (approved, same, reopened, reconfirmed, updated)
        snapshots = tx.conn.execute(
            """select revision,rule_version,total_wan,status from private.match_snapshots
               where org_id=%s and project_id=%s and revision=any(%s)
               and status<>'processing' order by revision""",
            (tx.actor.org, updated.id, [x.revision for x in items]),
        ).fetchall()
        assert snapshots == [
            (x.revision, x.ruleVersion, Decimal(x.totals.totalWan), x.status) for x in items
        ]
    for stage in range(3, 7):
        locked(group.peer, state, stage)
