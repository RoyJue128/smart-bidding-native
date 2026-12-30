"""供本轮实栈验收与离线演练共用的回环服务，使用正式本机适配器。
不得指定外部地址或载入真实身份。观测器仅在测试时显式传入。
"""

import asyncio
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.clients.documents.finalize import LocalFinalizer
from apps.api.clients.documents.import_sheet import LocalSheets
from apps.api.clients.documents.parse import LocalDocuments
from apps.api.clients.documents.split import LocalTenders
from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.clients.offline import (
    OfflineAdvisor,
    OfflineAuthor,
    OfflineExtractor,
    OfflineReviewer,
)
from apps.api.domain.authoring import Author
from apps.api.domain.matches import Advisor
from apps.api.domain.review import Finalizer, Reviewer
from apps.api.main import create_workbench
from scripts.dev.local_stack import Stack
from tests.m2.service import HOST, Group, _exercise, _listen
from tests.m7.probe import Probe

type Run = Callable[[FastAPI, str], None]


@dataclass(frozen=True)
class Adapters:
    advisor: Advisor = field(default_factory=OfflineAdvisor)
    author: Author = field(default_factory=OfflineAuthor)
    reviewer: Reviewer = field(default_factory=OfflineReviewer)
    finalizer: Finalizer = field(default_factory=LocalFinalizer)


def _app(stack: Stack, origin: str, adapters: Adapters) -> FastAPI:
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
        splitter=LocalTenders(),
        extractor=OfflineExtractor(),
        sheets=LocalSheets(),
        advisor=adapters.advisor,
        author=adapters.author,
        renderer=LocalRenderer(),
        finalizer=adapters.finalizer,
        reviewer=adapters.reviewer,
    )


def serve(stack: Stack, adapters: Adapters, run: Run) -> None:
    """仅为本轮临时栈提供同源服务。启动、回调、会话或回收失败时停止并上抛。"""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        origin = f"http://{HOST}:{sock.getsockname()[1]}"
        app = _app(stack, origin, adapters)
        config = uvicorn.Config(
            adapters.author.observe(app) if isinstance(adapters.author, Probe) else app,
            ws="none",
            access_log=False,
            log_config=None,
            proxy_headers=False,
            timeout_graceful_shutdown=10,
        )
        asyncio.run(_listen(uvicorn.Server(config), sock, lambda: run(app, origin)))


def exercise(stack: Stack, run: Callable[[Group, Probe], None]) -> None:
    """启动本轮独立组织与同源客户端，实际调用本机技能、存储与文档适配器。"""
    probe = Probe(stack)
    adapters = Adapters(author=probe, reviewer=probe, finalizer=probe)
    serve(
        stack,
        adapters,
        lambda app, origin: _exercise(stack, app, origin, lambda group: run(group, probe)),
    )
    assert not probe.invalid
