"""只在隔离栈创建大纲和正文应用。HTTP 流量限回环，真实适配器按本轮注入。
错误仅含测试源文件位置，禁止输出响应正文、会话和私桶地址。
"""

import asyncio
import socket
from collections.abc import Callable
from pathlib import Path

import uvicorn
from starlette.types import ASGIApp, Receive, Scope, Send

from apps.api.clients.documents.import_sheet import LocalSheets
from apps.api.clients.documents.parse import LocalDocuments
from apps.api.clients.documents.split import LocalTenders
from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.clients.offline import OfflineAdvisor, OfflineExtractor
from apps.api.main import create_workbench
from scripts.dev.local_stack import Stack
from tests.m2.service import HOST, Group, _exercise, _listen
from tests.m5.observer import Monitor


def _observe(app: ASGIApp, author: Monitor) -> ASGIApp:
    # 等到指定起草请求的后台处理也已返回，避免仅因查得过早而误判旧任务未覆盖正文。
    async def measured(scope: Scope, receive: Receive, send: Send) -> None:
        track = scope["type"] == "http" and scope["path"].endswith("/drafts") and author.kind
        # 页面场景等到真实单项任务首次读出，再放行相应技能，保证轮询路径可重复观测。
        path = scope.get("path", "")
        if author.polling and path.endswith(("/outline-plans", "/drafts")):
            author.poll.clear()
        await app(scope, receive, send)
        if author.polling and path.startswith("/api/jobs/") and path.rsplit("/", 1)[1].isdigit():
            author.poll.set()
        if track:
            author.finished.set()

    return measured


def exercise(
    stack: Stack,
    engine: LocalEmbeddings,
    run: Callable[[Group], None],
    author: Monitor,
) -> None:
    """在随机本机端口运行双组织场景。启动失败、断言失败和回收超时均上抛。"""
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
            documents=LocalDocuments(),
            embedder=engine,
            splitter=LocalTenders(),
            extractor=OfflineExtractor(),
            sheets=LocalSheets(),
            advisor=OfflineAdvisor(),
            author=author,
        )
        config = uvicorn.Config(
            _observe(app, author),
            ws="none",
            access_log=False,
            log_config=None,
            proxy_headers=False,
            timeout_graceful_shutdown=10,
        )
        asyncio.run(
            _listen(uvicorn.Server(config), sock, lambda: _exercise(stack, app, origin, run))
        )
