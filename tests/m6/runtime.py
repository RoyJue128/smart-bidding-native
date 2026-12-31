"""在临时回环地址装配正式文档服务及本机技能，复用前序组织与会话夹具。
只观测后台处理完成时点，不伪造 HTTP 响应或放宽沙箱。
"""

import asyncio
import socket
from collections.abc import Callable
from pathlib import Path

import uvicorn
from starlette.types import ASGIApp, Receive, Scope, Send

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.clients.documents.import_sheet import LocalSheets
from apps.api.clients.documents.parse import LocalDocuments
from apps.api.clients.documents.split import LocalTenders
from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.clients.offline import OfflineExtractor
from apps.api.main import create_workbench
from scripts.dev.local_stack import Stack
from tests.m2.service import HOST, Group, _exercise, _listen
from tests.m4.evidence import Advice
from tests.m5.observer import Monitor
from tests.m6.probe import Observed


def _observe(app: ASGIApp, probe: Observed) -> ASGIApp:
    async def measured(scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        submission = scope.get("method") == "POST" and path.endswith("/layouts")
        gate = probe.finished if submission else None
        if submission and probe.polling:
            probe.polled.clear()
        await app(scope, receive, send)
        if probe.polling and path.startswith("/api/jobs/") and path.rsplit("/", 1)[1].isdigit():
            probe.polled.set()
        if gate:
            gate.finished.set()

    return measured


type Run = Callable[[Group, Monitor, Advice, Observed], None]


def exercise(stack: Stack, run: Run) -> None:
    """使用临时栈运行指定验收。服务异常、调用越界或关闭超时向上抛出。"""
    author = Monitor()
    advisor = Advice()
    probe = Observed(LocalRenderer())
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
            embedder=LocalEmbeddings(),
            splitter=LocalTenders(),
            extractor=OfflineExtractor(),
            sheets=LocalSheets(),
            advisor=advisor,
            author=author,
            renderer=probe,
        )
        config = uvicorn.Config(
            _observe(app, probe),
            ws="none",
            access_log=False,
            log_config=None,
            proxy_headers=False,
            timeout_graceful_shutdown=10,
        )

        def scenario(group: Group) -> None:
            run(group, author, advisor, probe)
            assert not author.invalid

        asyncio.run(
            _listen(uvicorn.Server(config), sock, lambda: _exercise(stack, app, origin, scenario))
        )
