# 独立演练旧库升版、同容器数据库重启和迁移重放。仅能在此模块创建的一次性栈运行。
# 不接收现成连接或容器名；只比较合成项目、组织设置及旧账，不打印连接或业务内容。
from contextlib import ExitStack
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from apps.api.domain.online import MODELS
from apps.api.domain.records import Record
from apps.api.repositories.database import Postgres
from scripts.dev import local_stack
from scripts.dev.init_account import create_account
from scripts.dev.local_stack import Stack


def _baseline(root: Path) -> None:
    for folder, maximum in (("schema", 11), ("migrations", 7)):
        (root / folder).mkdir()
        for path in (local_stack.DB / folder).glob("*.sql"):
            if int(path.name.partition("_")[0]) <= maximum:
                copy2(path, root / folder / path.name)


def _legacy(stack: Stack) -> tuple[UUID, int]:
    account = create_account(stack)
    with stack.admin() as conn:
        assert conn.execute("select count(*) from private.schema_migrations").fetchone() == (7,)
        row = conn.execute(
            """insert into public.projects(org_id,owner_user_id,title)
              values(%s,%s,'合成旧项目') returning id""",
            (account.org_id, account.uid),
        ).fetchone()
        assert row and isinstance(row[0], int)
        project = row[0]
        conn.execute(
            """insert into public.engine_settings(org_id,version,offline_enabled)
             values(%s,1,false)""",
            (account.org_id,),
        )
        # 历史系统不开放应用写入，仅以迁移管理员预置旧结构允许的合成行。
        conn.execute(
            """insert into public.llm_outbound_logs(org_id,actor_id,project_id,request_id,
             skill_name,segment_ref,redacted,status) values (%s,%s,%s,%s,
             'tender-clause-extract','part-1',true,'succeeded')""",
            (account.org_id, account.uid, project, uuid4()),
        )
    return account.uid, project


def _upgraded(stack: Stack, uid: UUID, project: int) -> Record:
    stack.migrate()
    with Postgres(stack.database).begin(uid) as tx:
        mode = tx.settings()
        assert mode.revision == 1 and not mode.offline and mode.selected_model is None
        (old,) = tx.records(True, 1)
        assert old.model is None and old.target == f"{project} / part-1"
        tx.save_mode(True, 2)
        assert tx.settings().selected_model is None
        tx.save_model(MODELS[1], 3)
        tx.log(uuid4(), "选择模型", "设置/型号", "成功")
        assert tx.settings().offline
        return old


def _restart(stack: Stack) -> Postgres:
    # Docker 重启后可能重新分配本机端口。只重连本次随机创建的数据库容器。
    instance = stack._containers[0]
    local_stack._docker("restart", instance)
    bound = local_stack._docker("port", instance, "5432/tcp")
    host, _, port = bound.rpartition(":")
    assert host == "127.0.0.1" and port.isdecimal()
    old = urlsplit(stack.database)
    assert old.hostname == host and old.port
    endpoint = stack.database.replace(f"{host}:{old.port}", bound)
    with local_stack._database_ready(endpoint) as conn:
        assert conn.execute("select 1").fetchone() == (1,)
    stack.migrate()
    return Postgres(endpoint)


def run_upgrade() -> None:
    """无参数，自建并清理合成旧栈，真实重启后复查版本与数据。失败抛错。"""
    with TemporaryDirectory() as folder, ExitStack() as resources:
        root = Path(folder)
        _baseline(root)
        with patch.object(local_stack, "DB", root):
            stack = resources.enter_context(local_stack.isolated())
        uid, project = _legacy(stack)
        record = _upgraded(stack, uid, project)
        db = _restart(stack)
        with db.begin(uid) as tx:
            mode = tx.settings()
            assert mode.revision == 3 and mode.offline and mode.selected_model == MODELS[1]
            assert tx.records(True, 1) == [record]
            assert tx.records(False, 1)[0].model is None
            assert tx.conn.execute(
                "select count(*) from public.projects where org_id=%s and id=%s",
                (tx.actor.org, project),
            ).fetchone() == (1,)
    print("outbound upgrade 007 to 008, PostgreSQL restart and replay passed")


if __name__ == "__main__":
    run_upgrade()
