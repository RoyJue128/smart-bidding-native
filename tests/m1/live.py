"""仅以本轮临时栈执行 M1 真实接口、私桶、进程重启和浏览器验收。
不使用生产身份，不持久化控制管道、安全凭证或原始错误信息。
"""

import json
import os
import select
import stat
import sys
from collections.abc import Callable
from contextlib import ExitStack, redirect_stdout
from dataclasses import dataclass
from typing import TextIO

from fastapi import FastAPI

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Receipt
from apps.api.services import access
from scripts.dev.init_account import Account, create_account, disable_account, prepare_object
from scripts.dev.local_stack import Stack, isolated
from tests.m1 import scenarios as cases
from tests.m1.leases import claim, verify_leases
from tests.m1.scenarios import Member
from tests.m1.server import application, server
from tests.test_rls import run_rls

UI_SECONDS = 150


@dataclass(frozen=True, repr=False)
class Trial:
    """仅保留隔离数据准备函数返回的成员、试验对象以及停用动作。"""

    first: Member
    peer: Member
    other: Member
    file_id: int
    revision: int
    payload: bytes
    disable_peer: Callable[[], None]


def _member(account: Account, alias: str) -> Member:
    return Member(account.uid, account.account, account.password, alias)


def _prepare(stack: Stack) -> Trial:
    # 两套场景共用服务，账号与组织完全隔离，避免已有审计干扰计数。
    run_rls(stack)
    first = create_account(stack)
    peer = create_account(stack, administrator=first)
    other = create_account(stack)
    assert first.org_id == peer.org_id != other.org_id
    assert len({first.uid, peer.uid, other.uid}) == 3
    return Trial(
        _member(first, "内部管理员"),
        _member(peer, "投标专员"),
        _member(other, "内部管理员"),
        prepare_object(stack, first),
        1,
        b"bid-workbench-synthetic",
        lambda: disable_account(stack, first, peer),
    )


def _private(app: FastAPI, trial: Trial) -> None:
    db: Database = app.state.database
    for member in (trial.first, trial.peer, trial.other):
        with db.begin(member.uid) as tx:
            actor = tx.actor
        try:
            result = access.read_object(db, actor, app.state.storage, trial.file_id, trial.revision)
        except BusinessError as error:
            assert member == trial.other and error.code == Code.DENIED
        else:
            assert member != trial.other and result == trial.payload and result


def _stale_file(app: FastAPI, trial: Trial) -> None:
    db: Database = app.state.database
    with db.begin(trial.first.uid) as tx:
        actor = tx.actor
    try:
        access.read_object(db, actor, app.state.storage, trial.file_id, trial.revision + 1)
    except BusinessError as error:
        assert error.code == Code.STALE
        return
    raise AssertionError("不匹配的文件版本仍可读取")


def _before_restart(stack: Stack, trial: Trial) -> tuple[Receipt, Receipt]:
    with server(stack) as origin, ExitStack() as clients:
        app = application(stack, origin)
        db: Database = app.state.database
        first, peer, other = [
            clients.enter_context(cases.signed_in(origin, item))
            for item in (trial.first, trial.peer, trial.other)
        ]
        identifier = cases.organizations(first, peer, other)
        cases.audit(first, other, trial.first.alias, identifier)
        _private(app, trial)
        _stale_file(app, trial)
        cancelled = cases.cancel(first, cases.queued(db, trial.first, "取消重试"))
        cases.retry(first, cancelled, trial.first.alias)
        # 队列查询会唤醒任务。在停用和重启之前不让有效成员访问任务入口。
        blocked = cases.queued(db, trial.peer, "发起人停用")
        trial.disable_peer()
        cases.revoked(peer)
        valid = cases.queued(db, trial.first, "有效成员恢复")
        return blocked, valid


def _browser(pipe: TextIO, origin: str, member: Member, running: int) -> None:
    frame = {
        "origin": origin,
        "account": member.account,
        "password": member.password,
        "running": running,
    }
    print(json.dumps(frame), file=pipe, flush=True)
    if not select.select([sys.stdin], [], [], UI_SECONDS)[0] or sys.stdin.buffer.read(1) != b"":
        raise RuntimeError("浏览器未按期结束")


def _run(stack: Stack, trial: Trial, pipe: TextIO) -> None:
    blocked, valid = _before_restart(stack, trial)
    with server(stack) as origin, cases.signed_in(origin, trial.first) as client:
        db: Database = application(stack, origin).state.database
        cases.resumed(client, db, trial.first, blocked, valid)
        # 已领取的任务不会被首次 GET 自动执行，页面可以确定性地取消再重试。
        running = claim(db, trial.first, "页面任务恢复")
        _browser(pipe, origin, trial.first, running.id)
        cases.after_browser(db, trial.first, running)
    verify_leases(stack.database, db, trial.first)


def _pipe(stream: TextIO) -> bool:
    mode = os.fstat(stream.fileno()).st_mode
    return stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)


def _location(error: Exception) -> str:
    frame = error.__traceback__
    location = "live:0"
    while frame is not None:
        file = frame.tb_frame.f_code.co_filename.rsplit("/", 1)[-1]
        if file in {
            "live.py",
            "leases.py",
            "scenarios.py",
            "server.py",
            "local_stack.py",
            "test_rls.py",
            "init_account.py",
        }:
            location = f"{file[:-3]}:{frame.tb_lineno}"
        frame = frame.tb_next
    return location


def main() -> int:
    """从显式入口准备本轮数据并完成所有场景，返回零。失败只保留位置和阶段。"""
    if not (__debug__ and os.getenv("M1_LOCAL") == "1" and _pipe(sys.stdin) and _pipe(sys.stdout)):
        return 2
    control = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                trial = _prepare(stack)
                _run(stack, trial, control)
        except Exception as error:
            print(json.dumps({"failure": _location(error)}), file=control, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
