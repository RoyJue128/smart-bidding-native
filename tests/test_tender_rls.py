# 临时双组织环境核验招标版本、私桶绑定、包隔离与迟到任务。
# 不连接外部服务或已有业务数据库，不记录对象键、正文或授权信息。
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from apps.api.clients.storage import SupabaseStorage
from apps.api.domain.errors import BusinessError
from apps.api.domain.tenders import Clause, Delta, Document, Line, Package, Tender, Tenders
from apps.api.domain.workflow import Stage
from apps.api.repositories.database import Postgres, Unit
from scripts.dev.init_account import (
    FIXTURE_BYTES,
    Account,
    _upload,
    create_account,
    disable_account,
)
from scripts.dev.local_stack import Stack, isolated

LOCKED = (Stage.LOCKED,) * 6
OPEN = (Stage.OPEN, *LOCKED[1:])
CONFIRMED = (Stage.CONFIRMED, Stage.OPEN, *LOCKED[2:])
REOPENED = (Stage.ACTIVE, *LOCKED[1:])


def test_tender_keys() -> None:
    sql = Path("db/schema/07_tenders.sql").read_text()
    for table in ("tender_documents", "tender_clauses", "tender_official_templates"):
        assert f"alter table public.{table} enable row level security" in sql
    assert "unique(org_id,project_id,doc_kind,file_hash)" in sql


def _attach(stack: Stack, tx: Unit, p: int, kind: str) -> Document:
    key = f"orgs/{tx.actor.org}/{uuid4().hex}"
    _upload(stack, key)
    digest = sha256(FIXTURE_BYTES).hexdigest()
    document = tx.attach_tender(p, kind, "application/pdf", digest, key)
    storage = SupabaseStorage(stack.storage, stack.token("service_role"))
    org, bound, revision = tx.file_object(document.file_id)
    assert bound == key and revision == document.file_revision
    assert storage.read(tx.actor, org, bound) == FIXTURE_BYTES
    return document


def _claim(tx: Unit, state: Tender) -> int:
    assert state.job
    job = tx.job(state.job, True)
    assert job.current and job.project == state.project
    tx.transition(job, "running", "处理", 10)
    tx.renew_tender_job(job.id, job.revision + 1)
    assert tx.job(job.id).revision == job.revision + 1
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_tender_job(job.id, job.revision)
    return job.id


def _finish(tx: Unit, state: Tender, job: int) -> None:
    tx.transition(tx.job(job), "succeeded", "完成", 100)
    assert tx.tender(state.project) == state
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_tender_job(job, 2)


def _project(stack: Stack, tx: Unit) -> Tender:
    p = tx.new_project("合成项目", datetime.now(UTC) + timedelta(days=2))
    assert tx.tender(p) is None
    doc = _attach(stack, tx, p, "primary_tender")
    first = tx.save_tender(Tender(p, 1, "scanning", (doc,)), LOCKED, uuid4(), "tender_scan")
    job = _claim(tx, first)
    versions = (replace(doc, pages=2),)
    choices = (Package("1", "第一个包"), Package("2", "第二个包"))
    selected = replace(first, status="choose_package", documents=versions, packages=choices)
    _finish(tx, tx.save_tender(selected, LOCKED), job)
    pending = replace(selected, revision=2, package="2", status="decomposing")
    current = tx.save_tender(pending, LOCKED, uuid4(), "tender_package")
    assert not tx.job(job).current
    return current


def _clause(doc: int, ref: str, package: str) -> Clause:
    line = Line(ref, "合成字段", "第一章", "2.5", 1, (0.1, 0.1, 0.6, 0.2), package, "0.8499")
    return Clause(
        f"d{doc}-{ref}",
        doc,
        line,
        "redlines",
        "sec-02",
        "84.99",
        "red",
        True,
        True,
        "rule",
        "合成字段",
    )


def _publish(tx: Unit, pending: Tender) -> Tender:
    job = _claim(tx, pending)
    doc = pending.documents[0].id
    other = _clause(doc, "1", "1")
    chosen = _clause(doc, "2", "2")
    form = _clause(doc, "3", "")
    form = replace(
        form,
        table="templates",
        line=replace(form.line, chapter="第六章", template="投标函", fields=("单位",)),
    )
    state = replace(pending, status="ready", clauses=(chosen, form), max_bid_limit_wan="165.00")
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.save_tender(replace(state, clauses=(other, form)), OPEN)
    assert tx.tender(state.project) == pending
    _finish(tx, tx.save_tender(state, OPEN), job)
    assert tx.conn.execute(
        """select count(*) from public.tender_official_templates
        where project_id=%s""",
        (state.project,),
    ).fetchone() == (1,)
    return state


def _review(tx: Unit, state: Tender) -> Tender:
    p = state.project
    clauses = tuple(replace(c, confirmed=True) for c in state.clauses)
    for clause in clauses:
        tx.record_review(p, 3, uuid4(), clause.id, "single")
    updated = tx.save_tender(replace(state, revision=3, clauses=clauses), REOPENED)
    tx.record_review(p, 4, uuid4(), "", "stage")
    approved = tx.save_tender(replace(updated, revision=4), CONFIRMED)
    assert tx.project(p).stage == 2
    assert tx.conn.execute(
        """select count(*) from private.tender_reviews
        where project_id=%s""",
        (p,),
    ).fetchone() == (3,)
    return approved


def _addendum(stack: Stack, tx: Unit, approved: Tender) -> Tender:
    p = approved.project
    old, retained = approved.clauses
    doc = _attach(stack, tx, p, "addendum")
    updating = replace(
        approved, revision=5, documents=(*approved.documents, doc), status="updating"
    )
    upload = tx.save_tender(updating, CONFIRMED, uuid4(), "tender_addendum")
    job = _claim(tx, upload)
    assert tx.tender_receipt(p, doc.digest) == {"id": p, "revision": 5, "job": job}
    with pytest.raises(psycopg.errors.UniqueViolation), tx.conn.transaction():
        tx.attach_tender(p, doc.kind, doc.mime, doc.digest, f"orgs/{tx.actor.org}/{uuid4().hex}")
    after = _clause(doc.id, "1", "2")
    changed = replace(
        upload,
        status="ready",
        documents=(approved.documents[0], replace(doc, pages=1)),
        clauses=(after, retained),
        changes=(Delta("replace", old, after),),
    )
    _finish(tx, tx.save_tender(changed, REOPENED), job)
    assert tx.project(p).states == REOPENED and tx.project(p).stage == 1
    assert tx.conn.execute(
        """select count(*) from public.tender_clauses
        where project_id=%s""",
        (p,),
    ).fetchone() == (5,)
    assert tx.tender_receipt(p, doc.digest) == {"id": p, "revision": 5, "job": job}
    with pytest.raises(BusinessError):
        tx.save_tender(approved, CONFIRMED)
    assert tx.tender(p) == changed
    return changed


def _foreign(tx: Unit, state: Tender) -> None:
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.tender(state.project)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.file_object(state.documents[0].file_id)
    assert (
        tx.conn.execute("""select (select count(*) from public.tender_documents),
            (select count(*) from public.tender_clauses),
            (select count(*) from public.tender_official_templates),
            (select count(*) from private.tender_snapshots),
            (select count(*) from private.tender_reviews),
            (select count(*) from private.tender_inputs),
            (select count(*) from private.tender_members)""").fetchone()
        == (0,) * 7
    )
    local = tx.new_project("合成对照", None)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        raw = Tender(local, 1, "scanning", state.documents[:1])
        tx.save_tender(raw, LOCKED, uuid4(), "tender_scan")
    assert tx.tender(local) is None
    with pytest.raises(psycopg.errors.ForeignKeyViolation), tx.conn.transaction():
        tx.conn.execute(
            """insert into private.tender_reviews
            (org_id,project_id,revision,request_id,actor_id,clause_ref,action)
            values (%s,%s,1,%s,%s,'','stage')""",
            (tx.actor.org, state.project, uuid4(), tx.actor.uid),
        )


def _late(stack: Stack, admin: Account) -> None:
    member = create_account(stack, administrator=admin)
    db = Postgres(stack.database)
    with db.begin(member.uid) as tx:
        state = _project(stack, tx)
        job = _claim(tx, state)
    with db.begin(admin.uid) as tx, pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_tender_job(job, 2)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(member.uid) as tx:
        original = tx.job(job, True)
        tx.save_tender(
            replace(state, status="ready", clauses=(_clause(state.documents[0].id, "1", "2"),)),
            OPEN,
        )
        tx.conn.execute(
            "update public.async_jobs set lease_until=clock_timestamp() where id=%s", (job,)
        )
        tx.transition(original, "succeeded", "完成", 100)
    with db.begin(member.uid) as tx:
        assert tx.tender(state.project) == state
        assert tx.project(state.project).states == LOCKED
        tx.conn.execute("update public.async_jobs set lease_until=null where id=%s", (job,))
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_tender_job(job, 2)
        tx.transition(tx.job(job), "queued", "重试", 10)
        _claim(tx, state)
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_tender_job(job, 2)
    with db.begin(member.uid) as tx:
        disable_account(stack, admin, member)
        with pytest.raises(BusinessError, match="FORBIDDEN"):
            tx.renew_tender_job(job, 4)


def run_tender_rls(stack: Stack) -> None:
    """在本机隔离栈中创建合成组织与文件，测试版本、选包、复核及任务。失败抛异常。"""
    db = Postgres(stack.database)
    admin, foreign = create_account(stack), create_account(stack)
    with db.begin(admin.uid) as tx:
        assert isinstance(tx, Tenders)
        approved = _review(tx, _publish(tx, _project(stack, tx)))
        state = _addendum(stack, tx, approved)
    with db.begin(foreign.uid) as tx:
        _foreign(tx, state)
    _late(stack, admin)
    print("M3 RLS, package, review, addendum, lease and rollback passed")


if __name__ == "__main__":
    with isolated() as local:
        local.migrate()
        run_tender_rls(local)
