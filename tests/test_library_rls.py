# 在临时本机 Supabase 环境中验证 M2 的组织、版本、有效期和租约边界。
# 只使用合成输入。可复用联调的 Stack，不接收外部地址、账号或个人资料。
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.clients.storage import SupabaseStorage
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import Block, Entry, FieldValue, Hit, Library, Rules, Vector
from apps.api.repositories.database import Postgres, Unit
from scripts.dev.init_account import (
    FIXTURE_BYTES,
    Account,
    _upload,
    create_account,
    disable_account,
)
from scripts.dev.local_stack import Stack, isolated


def test_library_tables_isolated() -> None:
    sql = " ".join(file.read_text().lower() for file in Path("db/schema").glob("0[56]_*.sql"))
    for name in ("kb_nodes", "kb_assets", "history_bids", "knowledge_embeddings", "rule_configs"):
        assert f"alter table public.{name} enable row level security" in sql
    assert "vector(1536)" in sql and "vector_cosine_ops" in sql
    assert "jsonb_path_ops" in sql


def _key(tx: Unit) -> str:
    return f"orgs/{tx.actor.org}/{uuid4().hex}"


def _new(tx: Unit, category: str = "template", key: str | None = None) -> Entry:
    item = Entry("asset", "合成资料", "application/pdf", category=category)
    return tx.save_entry(item, key or _key(tx))


def _count(tx: Unit, item: Entry) -> int:
    row = tx.conn.execute(
        """select count(*) from public.knowledge_embeddings
            where source_type=%s and source_id=%s and source_version=%s""",
        (item.kind, item.id, item.revision),
    ).fetchone()
    assert row and type(row[0]) is int
    return row[0]


def _index(tx: Unit, item: Entry, v: Vector, text: str = "关键词") -> Entry:
    saved = tx.save_entry(
        replace(
            item,
            status="ready",
            pages=1,
            blocks=(Block("章节", text, 1),),
            sanitized=item.kind == "history",
        )
    )
    tx.index_entry(saved, (v,))
    return saved


def _certificate(tx: Unit, expires: str, v: Vector, category: str = "qualification") -> Entry:
    field = FieldValue("expires", expires, "85.00", 1)
    return _index(tx, replace(_new(tx, category), fields=(field,)), v)


def _today(tx: Unit) -> date:
    row = tx.conn.execute(
        "select (statement_timestamp() at time zone 'Asia/Shanghai')::date"
    ).fetchone()
    assert row and isinstance(row[0], date)
    return row[0]


def _rollover(tx: Unit, cert: Entry) -> None:
    # 只在临时库平移合成证书日期，保留已入库索引；不改变数据库时钟或运行时判定。
    tx.conn.execute(
        """update public.kb_assets
        set structured_meta=jsonb_set(structured_meta,'{expires}',to_jsonb(%s::text))
        where id=%s""",
        ((_today(tx) - timedelta(days=1)).isoformat(), cert.id),
    )
    assert _count(tx, cert) == 1


def _certificates(tx: Unit, near: Vector, far: Vector) -> Entry:
    tx.conn.execute("set local timezone='America/Los_Angeles'")
    day = _today(tx)
    for raw in ((day - timedelta(days=1)).isoformat(), "2025-02-30", ""):
        bad = _certificate(tx, raw, near)
        assert _count(tx, bad) == 0 and tx.file_object(bad.file_id)
    match = _certificate(tx, day.isoformat(), near, "company")
    valid = _index(tx, _new(tx), far, "备用")
    assert _count(tx, match) == 1
    assert tx.search("asset", "关键词", near, 1) == [Hit("asset", match.id, 1, 0)]
    _rollover(tx, match)
    # 先核验物化候选，再检查关键词与余弦均优先的过期项不会挤掉唯一有效候选。
    assert not tx.conn.execute(
        """select from private.eligible_sources
        where kind='asset' and id=%s""",
        (match.id,),
    ).fetchone()
    for term in ("关键词", "无关键词"):
        assert tx.search("asset", term, near, 1) == [Hit("asset", valid.id, 1, 0)]
    assert _count(tx, match) == 0 and tx.file_object(match.file_id)
    tx.remove_entry(valid)
    assert _count(tx, valid) == 0
    fresh = tx.save_entry(
        replace(
            match,
            revision=2,
            fields=(FieldValue("expires", (day + timedelta(days=1)).isoformat(), "85.00", 1),),
        ),
        _key(tx),
    )
    tx.index_entry(fresh, (near,))
    assert tx.prune_certificates() == 0 and _count(tx, fresh) == 1
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.index_entry(match, (near,))
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.file_object(match.file_id)
    return fresh


def _contract(tx: Unit, v: Vector) -> None:
    fields = tuple(FieldValue(name, "1", "90", 1) for name in ("stamp", "date"))
    item = _index(tx, replace(_new(tx, "contract"), fields=fields), v)
    target = Hit("asset", item.id, 1, 0)
    assert target not in tx.search("all", "关键词", v, 10)
    tx.save_rules(
        Rules(revision=1, required_contract_pages=("stamp", "date"), limit_warn_pct="90.05")
    )
    assert tx.rules().limit_warn_pct == "90.05"
    assert target in tx.search("all", "关键词", v, 10)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_rules(Rules(revision=1))
    tx.save_rules(Rules(revision=2))
    assert target not in tx.search("all", "关键词", v, 10)


def _history(tx: Unit, v: Vector) -> None:
    history = Entry("history", "合成工程", "application/pdf")
    local = tx.save_entry(history, _key(tx))
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.index_entry(local, (v,))
    with pytest.raises(BusinessError, match="INVALID_REQUEST"):
        tx.save_entry(replace(local, blocks=(Block("章节", "待核对", 1),)))
    local = _index(tx, local, v)
    project = tx.new_project("合成项目", None)
    archive = replace(history, source="system_archive", project=project, outcome="won")
    saved = _index(tx, tx.save_entry(archive, _key(tx)), v)
    assert tx.search("history", "关键词", v, 10) == [
        Hit("history", i.id, 1, 0) for i in (local, saved)
    ]
    tx.unindex(local.kind, local.id)
    assert _count(tx, local) == 0 and _count(tx, saved) == 1
    tx.remove_entry(saved)
    assert not tx.search("history", "关键词", v, 10)


def _foreign(tx: Unit, cert: Entry, owner: Account, v: Vector) -> None:
    assert not tx.entries("asset") and not tx.entries("history")
    assert not tx.search("all", "关键词", v, 10) and tx.rules() == Rules()
    assert tx.conn.execute("""select (select count(*) from public.kb_nodes),
        (select count(*) from private.library_versions),
        (select count(*) from public.knowledge_embeddings)""").fetchone() == (0, 0, 0)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.entry(cert.kind, cert.id)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.file_object(cert.file_id)
    with pytest.raises(psycopg.errors.InsufficientPrivilege), tx.conn.transaction():
        tx.conn.execute(
            """insert into public.kb_nodes(org_id,category_tab,title)
            values (%s,'product','合成')""",
            (owner.org_id,),
        )
    local = _new(tx)
    with pytest.raises(psycopg.errors.ForeignKeyViolation), tx.conn.transaction():
        tx.conn.execute(
            "update public.kb_assets set file_id=%s where id=%s", (cert.file_id, local.id)
        )
    tx.unindex(cert.kind, cert.id)


def _claim(tx: Unit) -> int:
    item = _new(tx)
    job = tx.library_job(item, uuid4(), "asset_parse")
    tx.transition(tx.job(job), "running", "解析", 10)
    tx.renew_library_job(job, 2)
    assert tx.job(job).revision == 2
    assert tx.conn.execute(
        """select lease_until=updated_at+interval '60 seconds'
        from public.async_jobs where id=%s""",
        (job,),
    ).fetchone() == (True,)
    return job


def _leases(tx: Unit) -> None:
    job = _claim(tx)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_library_job(job, 1)
    tx.conn.execute(
        "update public.async_jobs set lease_until=clock_timestamp() where id=%s", (job,)
    )
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_library_job(job, 2)
    tx.transition(tx.job(job), "queued", "重试", 10)
    tx.transition(tx.job(job), "running", "解析", 10)
    tx.transition(tx.job(job), "cancelled", "取消", 10)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_library_job(job, 5)
    second = _claim(tx)
    old = tx.job_entry(second)
    tx.save_entry(replace(old, revision=2, job=None), _key(tx))
    assert not tx.job(second).current
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_library_job(second, 2)


def _wait_past_expiry(db: Postgres, member: Account) -> None:
    # 领取版本不变，等锁期间越过租约截止点。续租与发布均应拒绝，业务写入回滚。
    with db.begin(member.uid) as tx:
        job = _claim(tx)
        tx.conn.execute(
            """update public.async_jobs set lease_until=clock_timestamp()
            +interval '0.5 seconds' where id=%s""",
            (job,),
        )
    with db.begin(member.uid) as tx, ThreadPoolExecutor(1) as pool:
        with db.begin(member.uid) as holder:
            holder.job(job, True)
            future = pool.submit(tx.renew_library_job, job, 2)
            holder.conn.execute("select pg_sleep(0.65)")
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            future.result(timeout=3)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(member.uid) as tx:
        tx.save_entry(replace(tx.job_entry(job), status="pending_review", pages=1))
        tx.transition(tx.job(job), "succeeded", "完成", 100)
    with db.begin(member.uid) as tx:
        assert tx.job(job).expired and tx.job_entry(job).status == "processing"


def _identity(stack: Stack, admin: Account, foreign: Account) -> None:
    db = Postgres(stack.database)
    member = create_account(stack, administrator=admin)
    with db.begin(member.uid) as tx:
        job = _claim(tx)
    with db.begin(admin.uid) as tx, pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_library_job(job, 2)
    with db.begin(foreign.uid) as tx, pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.renew_library_job(job, 2)
    with db.begin(member.uid) as tx:
        disable_account(stack, admin, member)
        with pytest.raises(BusinessError, match="FORBIDDEN"):
            tx.renew_library_job(job, 2)


def run_library_rls(stack: Stack) -> None:
    """输入本轮隔离栈，实测两组织、私桶与真实向量，断言失败时抛异常。"""
    db = Postgres(stack.database)
    model = LocalEmbeddings()
    near = model.embed("关键词")
    far = model.embed("备用")
    owner, other = create_account(stack), create_account(stack)
    storage = SupabaseStorage(stack.storage, stack.token("service_role"))
    with db.begin(owner.uid) as tx:
        assert isinstance(tx, Library)
        cert = _certificates(tx, near, far)
        _contract(tx, near)
        _history(tx, near)
        _leases(tx)
        key = _key(tx)
        _upload(stack, key)
        item = _new(tx, key=key)
        assert storage.read(tx.actor, tx.actor.org, key) == FIXTURE_BYTES
        assert tx.file_object(item.file_id) == (tx.actor.org, key, 1)
    with db.begin(other.uid) as tx:
        _foreign(tx, cert, owner, near)
        with pytest.raises(BusinessError, match="FORBIDDEN"):
            storage.read(tx.actor, owner.org_id, key)
    with db.begin(owner.uid) as tx:
        assert _count(tx, cert) == 1
    _wait_past_expiry(db, owner)
    _identity(stack, owner, other)
    print("M2 library RLS, private storage, eligibility, version withdrawal, lease checks passed")


if __name__ == "__main__":
    with isolated() as temporary:
        temporary.migrate()
        run_library_rls(temporary)
