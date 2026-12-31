"""仅在本轮回环服务上验证两个组织的 API 和浏览器。
真实文档与置信度校验使用独立入口和不同组织，共用同一临时栈。
"""

import asyncio
import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import httpx
import uvicorn
from fastapi import FastAPI

from apps.api.domain.library import Documents, Embedder
from apps.api.domain.records import Database
from apps.api.main import create_workbench
from scripts.dev.init_account import Account, create_account
from scripts.dev.local_stack import Stack
from tests.m1.scenarios import Member, signed_in

HOST = "127.0.0.1"
STARTUP = 30
SHUTDOWN = 20


@dataclass(frozen=True, repr=False)
class Group:
    origin: str
    account: Account
    db: Database
    app: FastAPI
    first: httpx.Client
    peer: httpx.Client
    other: httpx.Client
    peer_uid: UUID
    other_uid: UUID
    counts: Callable[[UUID, str, int], dict[int, int]]


def _observation(stack: Stack, *accounts: Account) -> Callable[[UUID, str, int], dict[int, int]]:
    orgs = {member.uid: member.org_id for member in accounts}

    def counts(uid: UUID, kind: str, identifier: int) -> dict[int, int]:
        # 直接统计本轮临时库的版本分布。业务侧的读取策略不能掩盖本应被移除的物理行。
        assert kind in {"asset", "history"} and identifier > 0
        with stack.admin() as connection:
            connection.execute("set transaction read only")
            rows = connection.execute(
                """select source_version, count(*) from public.knowledge_embeddings
                   where org_id=%s and source_type=%s and source_id=%s
                   group by source_version""",
                (orgs[uid], kind, identifier),
            )
            result: dict[int, int] = {}
            for revision, total in rows:
                assert type(revision) is int and type(total) is int and total > 0
                result[revision] = total
            return result

    return counts


def _member(account: Account, alias: str = "内部管理员") -> Member:
    return Member(account.uid, account.account, account.password, alias)


@contextmanager
def _members(stack: Stack, app: FastAPI, origin: str) -> Iterator[Group]:
    first, other = create_account(stack), create_account(stack)
    peer = create_account(stack, administrator=first)
    assert first.org_id == peer.org_id != other.org_id
    with (
        signed_in(origin, _member(first)) as owner,
        signed_in(origin, _member(peer, "投标专员")) as coworker,
        signed_in(origin, _member(other)) as outsider,
    ):
        for client in (owner, coworker, outsider):
            # 文档预览可能经过一次性无网转换，等待上限与接口短请求分开。
            client.timeout = httpx.Timeout(150.0, connect=5.0)
        yield Group(
            origin,
            first,
            app.state.database,
            app,
            owner,
            coworker,
            outsider,
            peer.uid,
            other.uid,
            _observation(stack, first, peer, other),
        )


def _exercise(stack: Stack, app: FastAPI, origin: str, scenario: Callable[[Group], None]) -> None:
    with _members(stack, app, origin) as group:
        scenario(group)


async def _ready(server: uvicorn.Server, worker: asyncio.Task[None]) -> None:
    async with asyncio.timeout(STARTUP):
        while not server.started:
            if worker.done():
                raise RuntimeError("工作台启动失败")
            await asyncio.sleep(0.05)


async def _listen(server: uvicorn.Server, sock: socket.socket, run: Callable[[], None]) -> None:
    worker = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        await _ready(server, worker)
        await asyncio.to_thread(run)
        if worker.done():
            raise RuntimeError("工作台意外中止")
    finally:
        server.should_exit = True
        await asyncio.wait_for(worker, timeout=SHUTDOWN)


def exercise(
    stack: Stack, documents: Documents, embedder: Embedder, scenario: Callable[[Group], None]
) -> None:
    """注入本轮适配器并运行指定场景。装配、校验或服务回收失败均向上抛出。"""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        origin = f"http://{HOST}:{sock.getsockname()[1]}"
        app = create_workbench(
            origin=origin,
            web_root=Path("apps/web/dist").resolve(),
            database_url=stack.database,
            auth_url=stack.auth,
            anon=stack.token("anon"),
            storage_url=stack.storage,
            storage_token=stack.token("service_role"),
            documents=documents,
            embedder=embedder,
        )
        config = uvicorn.Config(
            app,
            ws="none",
            access_log=False,
            log_config=None,
            proxy_headers=False,
            timeout_graceful_shutdown=10,
        )
        server = uvicorn.Server(config)
        asyncio.run(_listen(server, sock, lambda: _exercise(stack, app, origin, scenario)))
