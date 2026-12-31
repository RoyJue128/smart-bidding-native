# 验证组织台账的授权、占用与事实保留。只在一次性回环库演练，不向模型发送数据。
# 用真实角色、合成组织及分离的数据库事务模拟服务回调，不读取密钥或客户材料。
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import DEFAULT_MODEL
from apps.api.repositories.database import Postgres, Unit
from apps.api.repositories.outbound import _coordinates
from scripts.dev.init_account import Account, create_account, disable_account
from scripts.dev.local_stack import Stack, isolated
from tests.test_outbound_storage_jobs import run_outbound_jobs
from tests.test_outbound_storage_models import run_model_storage
from tests.test_tender_rls import _project, _publish

ASK = "assistant-message"
SEGMENT = "v2:s1:j0:l0:d0:p1:b1"
TERMINAL = ("succeeded", "failed", "rejected", "timeout")


def _setup(stack: Stack, db: Postgres, member: Account) -> int:
    with db.begin(member.uid) as tx:
        state = _publish(tx, _project(stack, tx))
        assert tx.project(state.project).revision == 2
        assert tx.settings(True).offline
        tx.save_mode(False, 1)
        return state.project


def _write(db: Postgres, uid: UUID, project: int, request: UUID, status: str) -> None:
    with db.begin(uid) as tx:
        tx.outbound(request, project, ASK, SEGMENT, status, DEFAULT_MODEL)


def _unavailable(db: Postgres, uid: UUID, project: int) -> None:
    # 只将本连接设为只读，让真实写入失败，其他组织及测试不受影响。
    with pytest.raises(BusinessError, match=Code.OFFLINE), db.begin(uid) as tx:
        tx.conn.execute("set transaction read only")
        tx.outbound(uuid4(), project, ASK, SEGMENT, "started", DEFAULT_MODEL)
    with db.begin(uid) as tx:
        assert not tx.records(True, 1)


def _business_rollback(db: Postgres, uid: UUID, project: int) -> None:
    request = uuid4()
    with pytest.raises(BusinessError, match=Code.BAD), db.begin(uid) as outer:
        outer.log(request, "回滚对照", "项目", "成功")
        _write(db, uid, project, request, "started")
        _write(db, uid, project, request, "succeeded")
        raise BusinessError(Code.BAD)
    with db.begin(uid) as tx:
        assert not any(r.action == "回滚对照" for r in tx.records(False, 1))
        actual = tx.records(True, 1)
        assert [r.result for r in actual] == ["succeeded", "started"]
        assert all(r.action == ASK and SEGMENT in r.target for r in actual)
        rows = tx.conn.execute(
            """select redacted,doc_id,latency_ms from public.llm_outbound_logs
            where org_id=%s and request_id=%s order by id""",
            (tx.actor.org, request),
        ).fetchall()
        assert rows[0] == (True, None, None)
        assert rows[1][:2] == (True, None) and isinstance(rows[1][2], int) and rows[1][2] >= 0


@pytest.mark.parametrize(
    "invalid",
    [
        "part-1",
        "v2:s0:j0:l0:d0:p1:b1",
        "v2:s7:j0:l0:d0:p1:b1",
        "v2:s1:j0:l0:d0:p0:b1",
        "v2:s1:j0:l0:d0:p1:b0",
        "v02:s1:j0:l0:d0:p1:b1",
        SEGMENT + "\n",
        SEGMENT + "合成内容",
        "v2:s1:j0:l0:d0:p1:b９",
        "v9223372036854775808:s1:j0:l0:d0:p1:b1",
    ],
)
def test_reject_untrusted_position(invalid: str) -> None:
    with pytest.raises(BusinessError, match=Code.DENIED):
        _coordinates(invalid)


def test_normalized_position() -> None:
    assert _coordinates(SEGMENT) == (2, 1, 0, 0, 0, 1, 1)


def _role(stack: Stack, member: Account) -> None:
    with stack.admin() as conn:
        conn.execute("set local role authenticated")
        conn.execute("select set_config('request.jwt.claim.sub',%s,true)", (str(member.uid),))
        assert conn.execute("select distinct org_id from public.llm_outbound_logs").fetchall() == [
            (member.org_id,)
        ]
        assert conn.execute(
            """select has_table_privilege(current_user,'public.llm_outbound_logs',
                'insert,update,delete,truncate')"""
        ).fetchone() == (False,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "select private.append_outbound(%s,1,%s,2,1,0,0,0,1,1,'started','deepseek-flash')",
                (uuid4(), ASK),
            )


def _denied(tx: Unit, project: int) -> None:
    for command in (
        "insert into public.llm_outbound_logs default values",
        "update public.llm_outbound_logs set status='succeeded'",
        "delete from public.llm_outbound_logs",
        "set local role workbench_ledger",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), tx.conn.transaction():
            tx.conn.execute(sql.SQL(command))
    for skill, segment, status in (
        ("summary", "part-1", "sent"),
        ("合成用途", SEGMENT, "started"),
        (ASK, SEGMENT + ":x", "started"),
        (ASK, SEGMENT, "合成结果"),
        (ASK, SEGMENT.replace("d0", "d1"), "started"),
        (ASK, SEGMENT.replace("j0:l0", "j1:l1"), "started"),
    ):
        with pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(uuid4(), project, skill, segment, status, DEFAULT_MODEL)
    with pytest.raises(BusinessError, match=Code.STALE):
        tx.outbound(uuid4(), project, ASK, SEGMENT.replace("v2", "v1"), "started", DEFAULT_MODEL)
    with pytest.raises(BusinessError, match=Code.STAGE):
        tx.outbound(uuid4(), project, ASK, SEGMENT.replace("s1", "s2"), "started", DEFAULT_MODEL)


def _pairing(db: Postgres, admin: Account, member: Account, project: int) -> None:
    for terminal in TERMINAL:
        request = uuid4()
        with pytest.raises(BusinessError, match=Code.DENIED):
            _write(db, admin.uid, project, request, terminal)
        _write(db, admin.uid, project, request, "started")
        with pytest.raises(BusinessError, match=Code.DUPLICATE):
            _write(db, admin.uid, project, request, "started")
        with pytest.raises(BusinessError, match=Code.DENIED):
            _write(db, member.uid, project, request, terminal)
        with db.begin(admin.uid) as tx, pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(request, project, ASK, SEGMENT.replace("b1", "b2"), terminal, DEFAULT_MODEL)
        _write(db, admin.uid, project, request, terminal)
        for duplicate in ("started", "failed", terminal):
            with pytest.raises(BusinessError, match=Code.DUPLICATE):
                _write(db, admin.uid, project, request, duplicate)


def _attempt(db: Postgres, uid: UUID, project: int, request: UUID) -> Code | None:
    try:
        _write(db, uid, project, request, "started")
    except BusinessError as error:
        return error.code
    return None


def _parallel(db: Postgres, uid: UUID, project: int) -> None:
    requests = (uuid4(), uuid4())
    with ThreadPoolExecutor(2) as pool:
        starts = [pool.submit(_attempt, db, uid, project, r) for r in requests]
        outcomes = [item.result(timeout=8) for item in starts]
    assert outcomes.count(None) == 1 and outcomes.count(Code.BUSY) == 1
    winner = requests[outcomes.index(None)]
    with db.begin(uid) as tx:
        tx.save_mode(True, 2)
    assert _attempt(db, uid, project, uuid4()) == Code.OFFLINE
    _write(db, uid, project, winner, "timeout")
    with db.begin(uid) as tx:
        tx.save_mode(False, 3)


def _switch(db: Postgres, member: Account, project: int) -> None:
    # 切换事务与出站抢同一把组织锁，锁释放后必须重新读取偏好。
    with ThreadPoolExecutor(1) as pool:
        with db.begin(member.uid) as tx:
            assert not tx.settings(lock=True).offline
            tx.save_mode(True, 4)
            future = pool.submit(_attempt, db, member.uid, project, uuid4())
            tx.conn.execute("select pg_sleep(0.15)")
            assert not future.done()
        assert future.result(timeout=7) == Code.OFFLINE
    with db.begin(member.uid) as tx:
        tx.save_mode(False, 5)


def _uncertain(db: Postgres, member: Account, project: int) -> None:
    request = uuid4()
    _write(db, member.uid, project, request, "started")
    with pytest.raises(BusinessError, match=Code.BAD), db.begin(member.uid) as tx:
        tx.outbound(request, project, ASK, SEGMENT, "succeeded", DEFAULT_MODEL)
        raise BusinessError(Code.BAD)
    assert _attempt(db, member.uid, project, uuid4()) == Code.BUSY
    _write(db, member.uid, project, request, "failed")


def _isolation(stack: Stack, db: Postgres, owner: Account, admin: Account, project: int) -> None:
    foreign = create_account(stack)
    other = _setup(stack, db, foreign)
    request = uuid4()
    _write(db, owner.uid, project, request, "started")
    with db.begin(foreign.uid) as tx:
        assert not tx.records(True, 1)
        with pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(request, project, ASK, SEGMENT, "started", DEFAULT_MODEL)
        with pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(request, other, ASK, SEGMENT, "failed", DEFAULT_MODEL)
    _write(db, foreign.uid, other, request, "started")
    _write(db, foreign.uid, other, request, "succeeded")
    with db.begin(owner.uid) as tx:
        disable_account(stack, admin, owner)
        with pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(request, project, ASK, SEGMENT, "failed", DEFAULT_MODEL)
    assert _attempt(db, owner.uid, project, uuid4()) == Code.SESSION
    assert _attempt(db, admin.uid, project, uuid4()) == Code.BUSY
    with db.begin(foreign.uid) as tx:
        assert len(tx.records(True, 1)) == 2
    _role(stack, foreign)


def run_outbound_storage(stack: Stack) -> None:
    """输入已迁移的临时栈，运行组织、租约与失败矩阵，失败抛错，成功无返回。"""
    db = Postgres(stack.database)
    admin = create_account(stack)
    project = _setup(stack, db, admin)
    member = create_account(stack, administrator=admin)
    with db.begin(admin.uid) as tx:
        _denied(tx, project)
    _unavailable(db, admin.uid, project)
    _business_rollback(db, admin.uid, project)
    _pairing(db, admin, member, project)
    _parallel(db, admin.uid, project)
    _switch(db, member, project)
    _uncertain(db, member, project)
    _isolation(stack, db, member, admin, project)
    print("outbound organization, pairing, independent rollback, isolation passed", flush=True)
    run_model_storage(stack)
    run_outbound_jobs(stack)


if __name__ == "__main__":
    with isolated() as temporary:
        run_outbound_storage(temporary)
