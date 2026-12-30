"""以临时成员身份只读核对版本、条款、补遗及逐条审计的实库关联。
新旧内容可在条款表共存，当前集合必须经本版快照成员关联。
"""

from decimal import Decimal
from hashlib import sha256

from apps.api.repositories.database import Unit
from tests.m2.service import Group
from tests.m3.materials import addendum
from tests.m3.wire import State

FIRST = ("scanning", "choose_package")
SECOND = ("decomposing", "ready")
UPDATED = ("updating", "ready")


def _snapshot(unit: Unit, item: State) -> None:
    project = unit.project(item.id)
    assert project.revision == item.revision and list(project.states) == item.states
    snapshot = unit.tender(item.id)
    assert snapshot and snapshot.revision == item.revision
    assert snapshot.package == item.package
    scope = (unit.actor.org, item.id)
    row = unit.conn.execute(
        """select id, phase, states from private.tender_snapshots
           where org_id=%s and project_id=%s and revision=%s order by id desc limit 1""",
        (*scope, item.revision),
    ).fetchone()
    assert row and (row[1], row[2]) == (item.status, item.states)
    members = unit.conn.execute(
        """select c.clause_ref,c.doc_id,c.confirmed,c.requirement_text
           from private.tender_members m join public.tender_clauses c
           on (m.org_id,m.project_id,m.clause_id)=(c.org_id,c.project_id,c.id)
           where m.org_id=%s and m.project_id=%s and m.snapshot_id=%s""",
        (*scope, row[0]),
    ).fetchall()
    expected = {(r.id, r.document, r.confirmed, r.text) for r in item.rows}
    assert len(members) == len(expected) == len(snapshot.clauses)
    assert (
        set(members)
        == expected
        == {(c.id, c.document, c.confirmed, c.text) for c in snapshot.clauses}
    )


def observe(group: Group, item: State, phases: tuple[str, ...]) -> None:
    """在指定版本核对发布次数及阶段状态，不把旧快照的历史行当成重复发布。"""
    with group.db.begin(group.account.uid) as unit:
        assert isinstance(unit, Unit)
        _snapshot(unit, item)
        scope = (unit.actor.org, item.id)
        found = unit.conn.execute(
            """select phase from private.tender_snapshots
               where org_id=%s and project_id=%s and revision=%s order by id""",
            (*scope, item.revision),
        ).fetchall()
        assert tuple(r[0] for r in found) == phases
        if phases == UPDATED:
            digest = sha256(addendum().body).hexdigest()
            assert unit.tender_receipt(item.id, digest) == {
                "id": item.id,
                "revision": item.revision,
                "job": item.job,
            }
        if phases == SECOND:
            assert unit.conn.execute(
                """select max_bid_limit_wan from public.projects where org_id=%s and id=%s""",
                scope,
            ).fetchone() == (Decimal("165.00"),)
        _counts(unit, item)


def _counts(unit: Unit, item: State) -> None:
    scope = unit.actor.org, item.id
    phases = unit.conn.execute(
        """select i.revision,j.job_type,j.status from private.tender_inputs i
           join public.async_jobs j on (i.org_id,i.project_id,i.job_id,i.revision)=
               (j.org_id,j.project_id,j.id,j.input_revision)
           where i.org_id=%s and i.project_id=%s order by i.revision""",
        scope,
    ).fetchall()
    expected = [(1, "tender_scan", "running" if item.status == "scanning" else "succeeded")]
    if item.package:
        expected.append((2, "tender_package", "succeeded"))
    if item.changes:
        expected.append((item.revision, "tender_addendum", "succeeded"))
    assert phases == expected
    counts = unit.conn.execute(
        """select (select count(*) from public.tender_documents where org_id=%s and project_id=%s),
                  (select count(*) from public.tender_official_templates
                    where org_id=%s and project_id=%s)""",
        (*scope, *scope),
    ).fetchone()
    assert counts == (1 + int(bool(item.changes)), len(item.tables.templates))


def reviews(group: Group, project: int, expected_stages: int) -> None:
    """从持久记录核对逐条动作、请求唯一性及责任人；校正应是同一条的单次确认。"""
    with group.db.begin(group.account.uid) as unit:
        assert isinstance(unit, Unit)
        scope = unit.actor.org, project
        events = unit.conn.execute(
            """select revision,clause_ref,action,request_id,actor_id from private.tender_reviews
               where org_id=%s and project_id=%s order by revision""",
            scope,
        ).fetchall()
        assert all(e[4] == group.account.uid for e in events)
        assert len({(e[3], e[1]) for e in events}) == len(events)
        assert [e[2] for e in events].count("stage") == expected_stages
        assert {"single", "edit", "revoke"} <= {e[2] for e in events}
        changes = [e for e in events if e[2] == "edit"]
        assert len(changes) == 1
        change = changes[0]
        assert sum(e[0] == change[0] for e in events) == 1
        saved = unit.conn.execute(
            """select c.confirmed, c.requirement_text, c.anchor->>'text'
               from private.tender_snapshots s join private.tender_members m
               on (s.org_id,s.project_id,s.id)=(m.org_id,m.project_id,m.snapshot_id)
               join public.tender_clauses c
               on (m.org_id,m.project_id,m.clause_id)=(c.org_id,c.project_id,c.id)
               where s.org_id=%s and s.project_id=%s and s.revision=%s and c.clause_ref=%s""",
            (*scope, change[0], change[1]),
        ).fetchall()
        assert len(saved) == 1
        confirmed, text, original = saved[0]
        assert confirmed is True and isinstance(text, str) and isinstance(original, str)
        assert text == "供货清单已核对，备用电池共十四套。" and "14套" in original.replace(" ", "")
