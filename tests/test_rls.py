# 验证组织边界在应用与数据库均有约束。
# 实库矩阵由本地集成入口执行，此处不连接开发或生产服务。
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from psycopg import sql

from apps.api.clients.auth import SupabaseAuth
from apps.api.domain.errors import BusinessError
from apps.api.domain.workflow import Actor, check_object
from apps.api.repositories.database import Postgres, Unit
from apps.api.services.sessions import Sessions
from scripts.dev import init_account as accounts
from scripts.dev.init_account import Account, create_account
from scripts.dev.local_stack import BOOTSTRAP, Stack, isolated

TABLES = (
    "organizations user_profiles projects project_stage_states async_jobs "
    "engine_settings audit_logs llm_outbound_logs file_objects"
).split()


@pytest.mark.parametrize("actual", [0, 2, -1])
def test_cross_organization_object(actual: int) -> None:
    actor = Actor(UUID(int=1), 1, "成员一")
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        check_object(actor, actual, "orgs/1/123")
    with pytest.raises(BusinessError):
        check_object(actor, 1, "orgs/10/123")


@pytest.mark.parametrize(
    "key", ["orgs/1/../2/file", "orgs/1/%2e%2e/file", "orgs/1//name", "orgs/1/"]
)
def test_object_key_is_opaque(key: str) -> None:
    with pytest.raises(BusinessError):
        check_object(Actor(UUID(int=1), 1, "成员一"), 1, key)


def test_rls_and_compound_foreign_keys() -> None:
    sql = "\n".join(path.read_text() for path in sorted(Path("db/schema").glob("0[1-4]_*.sql")))
    normalized = " ".join(sql.lower().split())
    assert "auth.uid()" in normalized
    assert "foreign key (org_id, project_id)" in normalized
    assert "storage.objects" in normalized
    for name in TABLES:
        assert f"alter table public.{name} enable row level security" in normalized


def test_identity_and_queue_guards() -> None:
    assert "create function auth.uid" not in BOOTSTRAP.lower()
    identity = Path("db/schema/01_identity.sql").read_text().lower()
    assert "auth.users" in identity and "banned_until" in identity and "deleted_at" in identity
    jobs = Path("db/schema/03_jobs_audit.sql").read_text().lower()
    assert "unique(org_id,actor_id,job_type,request_id)" in "".join(jobs.split())


def test_valid_object_key() -> None:
    check_object(Actor(UUID(int=1), 1, "成员一"), 1, f"orgs/1/{uuid4().hex}")


# 实库矩阵由联调入口显式调用。只能在本轮临时栈内生成数据，不能接收任意数据库地址。
DENIED = "FORBIDDEN"
REJECTED = {400, 401, 403, 404}


def _signup_closed(stack: Stack) -> None:
    response = httpx.post(
        stack.auth + "/signup",
        trust_env=False,
        json={"email": uuid4().hex + "@example.com", "password": token_urlsafe(32)},
    )
    assert response.status_code in {400, 403, 422}
    assert "signup_disabled" in response.text


def _user_token(stack: Stack, member: Account) -> str:
    grant = httpx.post(
        stack.auth + "/token?grant_type=password",
        trust_env=False,
        json={"email": member.account, "password": member.password},
    )
    assert grant.status_code == 200
    value = grant.json()["access_token"]
    if not isinstance(value, str) or not value:
        raise AssertionError("未收到临时授权")
    return value


def _bucket(stack: Stack, key: str, owner: Account, foreign: Account) -> None:
    path = f"/object/{accounts.BUCKET}/{key}"
    sign = f"/object/sign/{accounts.BUCKET}/{key}"
    with httpx.Client(base_url=stack.storage, timeout=5, trust_env=False) as client:
        assert client.get(f"/object/public/{accounts.BUCKET}/{key}").status_code in REJECTED
        client.headers["Authorization"] = "Bearer " + stack.token("service_role")
        content = client.get(path)
        assert content.status_code == 200 and content.content == accounts.FIXTURE_BYTES
        signature = client.post(sign, json={"expiresIn": 300})
        assert signature.status_code == 200
        valid = signature.json()["signedURL"].startswith(sign + "?token=")
        assert valid
        for token in (stack.token("anon"), _user_token(stack, owner), _user_token(stack, foreign)):
            client.headers["Authorization"] = "Bearer " + token
            assert client.get(path).status_code in REJECTED
            assert client.post(sign, json={"expiresIn": 300}).status_code in REJECTED
            upload = client.post(
                f"/object/{accounts.BUCKET}/orgs/{owner.org_id}/{uuid4().hex}",
                content=accounts.FIXTURE_BYTES,
                headers={"Content-Type": "application/octet-stream"},
            )
            assert upload.status_code in REJECTED


def _ordinary_role(stack: Stack, member: Account) -> None:
    with stack.admin() as conn:
        conn.execute("set local role authenticated")
        assert conn.execute("select id from public.projects").fetchall() == []
        conn.execute("select set_config('request.jwt.claim.sub',%s,true)", (str(member.uid),))
        assert conn.execute("select distinct org_id from public.projects").fetchall() == [
            (member.org_id,)
        ]
        assert conn.execute("select id from storage.objects").fetchall() == []
        for table in ("user_profiles", "projects", "audit_logs", "engine_settings", "async_jobs"):
            row = conn.execute(
                """select has_table_privilege(current_user,%s,'insert,update,delete')""",
                ("public." + table,),
            ).fetchone()
            assert row == (False,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
            conn.execute("update public.user_profiles set active=false where id=auth.uid()")


def _foreign_sql(tx: Unit, owner: Account, project: int) -> None:
    for table in TABLES:
        query = sql.SQL("select id from public.{} where org_id=%s").format(sql.Identifier(table))
        assert not tx.conn.execute(query, (owner.org_id,)).fetchall()
    with pytest.raises(psycopg.errors.InsufficientPrivilege), tx.conn.transaction():
        tx.conn.execute(
            "insert into public.projects(org_id,owner_user_id,title) values (%s,%s,%s)",
            (owner.org_id, owner.uid, "合成越界"),
        )
    with pytest.raises(psycopg.errors.ForeignKeyViolation), tx.conn.transaction():
        tx.conn.execute(
            """insert into public.project_stage_states(org_id,project_id,stage_no)
               values (%s,%s,1)""",
            (tx.actor.org, project),
        )
    assert (
        tx.conn.execute(
            "update public.projects set title='合成修改' where id=%s", (project,)
        ).rowcount
        == 0
    )


def _foreign(tx: Unit, owner: Account, project: int, job: int, file_id: int) -> None:
    assert not tx.projects("", "all") and not tx.jobs() and tx.settings().revision == 0
    for method, identifier in (
        (tx.project, project),
        (tx.job, job),
        (tx.job_owner, job),
        (tx.file_object, file_id),
    ):
        with pytest.raises(BusinessError, match=DENIED):
            method(identifier)
    with pytest.raises(BusinessError, match=DENIED):
        tx.enqueue(project, 1, uuid4(), "project_init")
    with pytest.raises(BusinessError, match=DENIED):
        tx.outbound(uuid4(), project, "summary", "part-1", "sent")
    _foreign_sql(tx, owner, project)


def _persist(db: Postgres, member: Account, admin: Account) -> tuple[int, int]:
    request = uuid4()
    with db.begin(member.uid) as tx:
        assert tx.before(request, "fixture") is None
        project = tx.new_project("合成项目", None)
        job = tx.enqueue(project, 1, request, "project_init")
        tx.receipt(request, "fixture", {"id": project, "job": job})
        tx.log(request, "新建项目", f"项目/{project}", "成功")
        tx.save_mode(True, 1)
    with db.begin(member.uid) as tx:
        assert tx.before(request, "fixture") == {"id": project, "job": job}
        with pytest.raises(BusinessError, match="REQUEST_CONFLICT"):
            tx.before(request, "changed")
        with pytest.raises(psycopg.errors.UniqueViolation), tx.conn.transaction():
            tx.enqueue(project, 1, request, "project_init")
        tx.transition(tx.job(job, True), "running", "核对阶段", 50)
    with db.begin(admin.uid) as tx:
        assert tx.before(request, "fixture") is None
        assert tx.enqueue(project, 1, request, "project_init") != job
        assert tx.job_owner(job).uid == member.uid
        assert tx.job(job).progress == 50
        assert len(tx.project(project).states) == 6
        assert tx.settings().revision == 1 and not tx.records(True, 7)
        assert any(record.action == "新建项目" for record in tx.records(False, 7))
        with pytest.raises(psycopg.errors.InsufficientPrivilege), tx.conn.transaction():
            tx.conn.execute("delete from public.audit_logs where org_id=%s", (admin.org_id,))
    return project, job


def _leases(db: Postgres, member: Account, job: int, project: int) -> None:
    # 同一事务内令领取后才到期的租约失效，事务起点时间会错误放行。
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(member.uid) as tx:
        held = tx.job(job, True)
        tx.new_project("应当回滚", None)
        tx.conn.execute(
            "update public.async_jobs set lease_until=clock_timestamp() where org_id=%s and id=%s",
            (member.org_id, job),
        )
        assert tx.job(job).expired
        tx.transition(held, "succeeded", "完成", 100)
    with db.begin(member.uid) as tx:
        assert not tx.projects("应当回滚", "all")
        with pytest.raises(BusinessError, match=DENIED):
            tx.outbound(uuid4(), project, "summary", "part-1", "sent")
        tx.conn.execute(
            "update public.async_jobs set lease_until=null where org_id=%s and id=%s",
            (member.org_id, job),
        )
        assert tx.job(job).expired
        for state in ("queued", "cancelled", "queued", "running"):
            tx.transition(tx.job(job), state, "恢复", 50)
            assert not tx.job(job).expired


def _revocation(stack: Stack, admin: Account, member: Account, job: int) -> None:
    db = Postgres(stack.database)
    provider = SupabaseAuth(stack.auth)
    reset = accounts.reset_account(stack, admin, member)
    with pytest.raises(BusinessError, match="LOGIN_FAILED"):
        provider.authenticate(member.account, member.password)
    sessions = Sessions(db, provider)
    handle, _ = sessions.login(reset.account, reset.password, "")
    assert sessions.resolve(handle).actor.uid == member.uid
    # 单独验证 Auth 后台直接封禁，成员表仍然有效，业务旧会话必须即时失效。
    result = httpx.put(
        stack.auth + f"/admin/users/{member.uid}",
        json={"ban_duration": "1h"},
        headers={"Authorization": "Bearer " + stack.token("service_role")},
        trust_env=False,
    )
    assert result.status_code == 200
    with pytest.raises(BusinessError, match="UNAUTHENTICATED"):
        sessions.resolve(handle)
    with db.begin(admin.uid) as tx, pytest.raises(BusinessError, match=DENIED):
        tx.job_owner(job)
    other = create_account(stack, administrator=admin)
    handle, _ = sessions.login(other.account, other.password, "")
    accounts.disable_account(stack, admin, other)
    with pytest.raises(BusinessError, match="UNAUTHENTICATED"):
        sessions.resolve(handle)
    with pytest.raises(BusinessError, match="LOGIN_FAILED"):
        provider.authenticate(other.account, other.password)
    with pytest.raises(BusinessError, match=DENIED):
        accounts.reset_account(stack, admin, other)


def run_rls(stack: Stack) -> None:
    """传入已启动的独立临时栈，执行双组织实测，无返回。权限或持久化异常直接失败。"""
    _signup_closed(stack)
    db = Postgres(stack.database)
    admin = create_account(stack)
    foreign = create_account(stack)
    member = create_account(stack, administrator=admin)
    with pytest.raises(BusinessError, match=DENIED):
        accounts.reset_account(stack, foreign, member)
    with pytest.raises(BusinessError, match=DENIED):
        create_account(stack, administrator=member)
    project, job = _persist(db, member, admin)
    file_id = accounts.prepare_object(stack, member, project)
    stack.migrate()
    with db.begin(admin.uid) as tx:
        org, key, revision = tx.file_object(file_id)
        assert org == admin.org_id and revision == 1
    _leases(db, member, job, project)
    _ordinary_role(stack, member)
    _bucket(stack, key, member, foreign)
    with db.begin(foreign.uid) as tx:
        _foreign(tx, member, project, job, file_id)
    with stack.admin() as conn:
        conn.execute(
            "update public.file_objects set active=false where org_id=%s and id=%s",
            (member.org_id, file_id),
        )
    with db.begin(member.uid) as tx, pytest.raises(BusinessError, match=DENIED):
        tx.file_object(file_id)
    _revocation(stack, admin, member, job)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("请启用 Python 断言")
    with isolated() as temporary:
        run_rls(temporary)
    print("PostgreSQL / Auth / Storage 双组织实测通过")
