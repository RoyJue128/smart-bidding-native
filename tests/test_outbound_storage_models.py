# 仅在合成组织中演练设置共享版本和模型实际记账。模型测试不读取环境或发送请求。
# 业务决定由服务完成，此处只验证独立事务、审计和原始证据不会被改写。
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import psycopg
import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import ASK, DEFAULT_MODEL, MODELS
from apps.api.domain.operations import ModelWriter, Outbound
from apps.api.repositories.database import Postgres, Unit
from scripts.dev.init_account import create_account
from scripts.dev.local_stack import Stack
from tests.test_tender_rls import _project, _publish

PRO = MODELS[1]
SEGMENT = "v2:s1:j0:l0:d0:p1:b1"


def _invalid(tx: Unit, project: int) -> None:
    assert isinstance(tx, ModelWriter) and isinstance(tx, Outbound)
    for value in ("", "deepseek-chat", "deepseek-flash ", "DEEPSEEK-FLASH", "\n" + PRO):
        with pytest.raises(BusinessError, match=Code.BAD):
            tx.save_model(value, 1)
        with pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(uuid4(), project, ASK, SEGMENT, "started", value)
    with pytest.raises(BusinessError, match=Code.DENIED):
        tx.outbound(uuid4(), project, ASK, SEGMENT, "started")
    with pytest.raises(psycopg.errors.CheckViolation), tx.conn.transaction():
        tx.conn.execute(
            """insert into public.engine_settings(org_id,version,offline_enabled,
            selected_model) values (%s,1,false,'deepseek-chat')""",
            (tx.actor.org,),
        )
    assert tx.settings().selected_model is None and not tx.records(True, 1)


def _choose(tx: Unit, model: str, version: int) -> None:
    tx.save_model(model, version)
    tx.log(uuid4(), "选择模型", "设置/型号", "成功")


def _rollback(db: Postgres, uid: UUID) -> None:
    with pytest.raises(BusinessError, match=Code.BAD), db.begin(uid) as tx:
        _choose(tx, PRO, 1)
        raise BusinessError(Code.BAD)
    with db.begin(uid) as tx:
        current = tx.settings()
        assert current.revision == 0 and current.offline and current.selected_model is None
        assert not any(item.action == "选择模型" for item in tx.records(False, 1))
        _choose(tx, DEFAULT_MODEL, 1)
        assert tx.settings().offline
        tx.save_mode(False, 2)
        assert tx.settings().selected_model == DEFAULT_MODEL
        with pytest.raises(BusinessError, match=Code.STALE):
            tx.save_model(PRO, 2)
        assert not tx.records(True, 1)


def _race(db: Postgres, uid: UUID) -> None:
    def stale_write() -> None:
        with db.begin(uid) as other:
            other.save_mode(True, 3)

    with ThreadPoolExecutor(1) as pool:
        with db.begin(uid) as tx:
            _choose(tx, PRO, 3)
            attempt = pool.submit(stale_write)
            tx.conn.execute("select pg_sleep(0.1)")
            assert not attempt.done()
        with pytest.raises(BusinessError, match=Code.STALE):
            attempt.result(timeout=7)
    with db.begin(uid) as tx:
        current = tx.settings()
        assert current.selected_model == PRO and not current.offline and current.revision == 3


def _frozen(db: Postgres, uid: UUID, peer: UUID, project: int) -> None:
    request = uuid4()
    with db.begin(uid) as tx:
        tx.outbound(request, project, ASK, SEGMENT, "started", DEFAULT_MODEL)
        with pytest.raises(BusinessError, match=Code.DUPLICATE):
            tx.outbound(request, project, ASK, SEGMENT, "succeeded", DEFAULT_MODEL)
    _race(db, peer)
    with db.begin(uid) as tx:
        with pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(request, project, ASK, SEGMENT, "succeeded", PRO)
        tx.outbound(request, project, ASK, SEGMENT, "succeeded", DEFAULT_MODEL)
    with db.begin(uid) as tx:
        with pytest.raises(BusinessError, match=Code.STALE):
            tx.outbound(uuid4(), project, ASK, SEGMENT, "started", DEFAULT_MODEL)
        previous = tx.records(True, 1)
        assert len(previous) == 2 and all(item.model == DEFAULT_MODEL for item in previous)
        assert tx.conn.execute(
            """select distinct engine_version from public.llm_outbound_logs
            where org_id=%s and request_id=%s""",
            (tx.actor.org, request),
        ).fetchall() == [(2,)]
        request = uuid4()
        tx.outbound(request, project, ASK, SEGMENT, "started", PRO)
    with db.begin(uid) as tx:
        tx.save_mode(True, 4)
        tx.outbound(request, project, ASK, SEGMENT, "timeout", PRO)
        assert tx.settings().selected_model == PRO and tx.settings().offline
        assert [item.model for item in tx.records(True, 1)] == [
            PRO,
            PRO,
            DEFAULT_MODEL,
            DEFAULT_MODEL,
        ]
        logs = tx.records(False, 1)
        assert all(item.model is None for item in logs)
        assert sum(item.action == "选择模型" for item in logs) == 2


def run_model_storage(stack: Stack) -> None:
    """输入隔离栈，验证设置持久化、模型冻结及组织隔离，失败抛错。"""
    db = Postgres(stack.database)
    admin = create_account(stack)
    peer = create_account(stack, administrator=admin)
    other = create_account(stack)
    with db.begin(admin.uid) as tx:
        project = _publish(tx, _project(stack, tx)).project
        _invalid(tx, project)
    _rollback(db, admin.uid)
    _frozen(db, admin.uid, peer.uid, project)
    with db.begin(other.uid) as tx:
        current = tx.settings()
        assert current.selected_model is None and current.revision == 0
        assert not tx.records(True, 1)
    print("outbound model, shared revision, audit rollback and frozen choice passed")
