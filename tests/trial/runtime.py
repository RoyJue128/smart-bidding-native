"""联调服务只接受回环替身。全程绑定同一个临时栈，不接收外部数据库地址。
除模型传输和故障注入外使用正式适配器，禁用预训练模型下载与生产连接。
"""

import asyncio
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Never
from unittest.mock import patch

import uvicorn

from apps.api.clients import deepseek_wire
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
from apps.api.main import create_workbench
from scripts.dev.local_stack import Stack
from tests.deepseek_semantic_stub import semantic_stub
from tests.deepseek_stub import Stub, deepseek_stub
from tests.m2.service import HOST, Group, _exercise, _listen


def _blocked() -> Never:
    raise AssertionError("验收禁止使用公网模型")


def exercise(stack: Stack, run: Callable[[Group, Stub], None], *, semantic: bool = False) -> None:
    """创建回环 HTTP 模型、业务站点及双组织，等待回调内任务全部完成。"""
    with (
        patch.object(deepseek_wire, "official", _blocked),
        semantic_stub() if semantic else deepseek_stub(timeout=2) as stub,
        socket.socket() as sock,
    ):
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
            documents=LocalDocuments(),
            embedder=LocalEmbeddings(),
            splitter=LocalTenders(),
            extractor=OfflineExtractor(),
            sheets=LocalSheets(),
            advisor=OfflineAdvisor(),
            author=OfflineAuthor(),
            renderer=LocalRenderer(),
            finalizer=LocalFinalizer(),
            reviewer=OfflineReviewer(),
            online=stub.client,
        )
        config = uvicorn.Config(
            app,
            ws="none",
            access_log=False,
            log_config=None,
            proxy_headers=False,
            timeout_graceful_shutdown=10,
        )

        def perform() -> None:
            _exercise(stack, app, origin, lambda group: run(group, stub))

        asyncio.run(_listen(uvicorn.Server(config), sock, perform))
        assert stub.authenticated == stub.attempts == len(stub.requests)
