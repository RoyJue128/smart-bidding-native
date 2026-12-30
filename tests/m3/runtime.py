"""只在临时栈装配真实同源服务，分别验证进程重启和双组织访问。
通过已有匿名管道和内存传递本轮身份，不开测试路由，不持久化凭据。
"""

import asyncio
import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from apps.api.clients.documents.parse import LocalDocuments
from apps.api.clients.documents.split import LocalTenders
from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.clients.offline import OfflineExtractor
from apps.api.domain.tenders import Extractor, Split, Splitter
from apps.api.main import create_workbench
from scripts.dev.init_account import create_account
from scripts.dev.local_stack import Stack
from tests.m1.scenarios import JOBS, PROJECTS, signed_in
from tests.m1.server import HOST, _close, _serve
from tests.m2.service import Group, _exercise, _listen, _member
from tests.m2.wire import Change, Receipt, denied, read, request
from tests.m3.materials import TITLE, packages
from tests.m3.wire import SCAN, finish, select, tables, upload, wait

READY_SECONDS = 60


class Unavailable:
    def split(self, content: bytes, mime: str) -> Split:
        """仅复现首次解析不可用，不能替代重启后的真实文档处理。"""
        raise RuntimeError("本轮模拟解析不可用")


def _app(stack: Stack, origin: str, splitter: Splitter, extractor: Extractor) -> FastAPI:
    return create_workbench(
        origin=origin,
        web_root=Path("apps/web/dist").resolve(),
        database_url=stack.database,
        auth_url=stack.auth,
        anon=stack.token("anon"),
        storage_url=stack.storage,
        storage_token=stack.token("service_role"),
        documents=LocalDocuments(),
        embedder=LocalEmbeddings(),
        splitter=splitter,
        extractor=extractor,
    )


def exercise(
    stack: Stack, splitter: Splitter, extractor: Extractor, run: Callable[[Group], None]
) -> None:
    """用指定的解析及抽取端口启动回环服务，执行后回收，超时或场景失败上抛。"""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        origin = f"http://{HOST}:{sock.getsockname()[1]}"
        app = _app(stack, origin, splitter, extractor)
        config = uvicorn.Config(
            app,
            ws="none",
            access_log=False,
            log_config=None,
            proxy_headers=False,
            timeout_graceful_shutdown=10,
        )
        asyncio.run(
            _listen(uvicorn.Server(config), sock, lambda: _exercise(stack, app, origin, run))
        )


def _worker(channel: Connection, stack: Stack, fail: bool) -> None:
    with channel, socket.socket() as sock:
        sock.bind((HOST, 0))
        origin = f"http://{HOST}:{sock.getsockname()[1]}"
        splitter: Splitter = Unavailable() if fail else LocalTenders()
        app = _app(stack, origin, splitter, OfflineExtractor())
        asyncio.run(_serve(channel, sock, app, origin))


@contextmanager
def _process(stack: Stack, fail: bool) -> Iterator[str]:
    context = get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_worker, args=(child, stack, fail))
    with parent, child:
        process.start()
        child.close()
        try:
            if not parent.poll(READY_SECONDS):
                raise RuntimeError("本轮工作台重启超时")
            yield parent.recv_bytes(64).decode("ascii")
        finally:
            _close(process, parent)


def restart(stack: Stack) -> None:
    """模拟一次解析失败后实际重启 API 进程。原请求、项目及任务可续用，旧版不可重领。"""
    member = _member(create_account(stack))
    form = upload(packages(), title=TITLE)
    with _process(stack, True) as url, signed_in(url, member) as client:
        ticket = read(client.post(PROJECTS, json=form), Receipt, 202)
        failed = wait(client, ticket, SCAN, "failed")
        assert failed.current and not tables(client, ticket).rows
    with _process(stack, False) as url, signed_in(url, member) as client:
        assert read(client.post(PROJECTS, json=form), Receipt, 202) == ticket
        assert wait(client, ticket, SCAN, "failed") == failed
        path = f"{JOBS}/{ticket.job}/retries"
        retry = request(failed.revision)
        receipt = read(client.post(path, json=retry), Change, 202)
        assert receipt.id == ticket.job and receipt.revision == failed.revision + 1
        assert read(client.post(path, json=retry), Change, 202) == receipt
        pending = finish(client, ticket, SCAN)
        ready = select(client, pending, "1")
        assert ready.one("488万元").package == "1" and ready.one("120日").package == ""
        assert not any("165" in row.original or "备用电池" in row.original for row in ready.rows)
        denied(client.post(path, json=request(failed.revision)), 409, "STALE_VERSION")
        assert tables(client, ready) == ready
        assert len(client.get(PROJECTS).json()) == 1
