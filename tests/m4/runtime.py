"""只在隔离栈创建阶段二应用。HTTP 流量限回环，真实适配器按本轮注入。
错误仅含测试源文件位置，禁止输出响应正文、会话和私桶地址。
"""

import asyncio
import socket
from collections.abc import Callable
from pathlib import Path

import uvicorn

from apps.api.clients.documents.import_sheet import LocalSheets
from apps.api.clients.documents.parse import LocalDocuments
from apps.api.clients.documents.split import LocalTenders
from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.clients.offline import OfflineAdvisor, OfflineExtractor
from apps.api.domain.matches import Advisor
from apps.api.main import create_workbench
from scripts.dev.local_stack import Stack
from tests.m2.service import HOST, Group, _exercise, _listen


def exercise(
    stack: Stack,
    engine: LocalEmbeddings,
    run: Callable[[Group], None],
    advisor: Advisor | None = None,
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
            advisor=advisor or OfflineAdvisor(),
        )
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


def location(error: Exception) -> str:
    """只返回本地测试栈的固定位置，不回显输入值或异常消息。"""
    frame = error.__traceback__
    points = []
    while frame:
        path = Path(frame.tb_frame.f_code.co_filename)
        if path.is_relative_to(Path.cwd() / "tests") or path.name == "local_stack.py":
            points.append(f"{path.stem}:{frame.tb_lineno}")
        frame = frame.tb_next
    return "/".join(points[-4:]) or "runtime:0"
