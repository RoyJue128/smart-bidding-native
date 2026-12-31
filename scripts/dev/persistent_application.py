# 将正式本地适配器、短时服务凭据与模型端口装配到同源工作台。
# 只接受已保留的回环监听套接字，不导入测试夹具、不向 Web 传递模型配置。
import socket
import time
from collections.abc import Callable, Mapping
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from apps.api.clients.deepseek import DeepSeek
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
from apps.api.clients.storage import SupabaseStorage
from apps.api.domain.errors import BusinessError
from apps.api.domain.online import Online
from apps.api.main import create_workbench
from scripts.dev.local_stack import SERVICE_SECONDS, Stack
from scripts.dev.persistent_state import CONFIG_ERROR, ROOT, STOP, LocalError, read_private

type Engine = tuple[Online | None, str]


def model(values: Mapping[str, str]) -> Engine:
    """按同一映射返回模型端口和服务端默认型号，缺密钥仍校验型号，非法配置拒绝。"""
    try:
        return DeepSeek.from_env(values), DeepSeek.default_model(values)
    except BusinessError:
        raise LocalError(CONFIG_ERROR) from None


def _app(stack: Stack, origin: str, engine: Engine) -> FastAPI:
    online, default_model = engine
    return create_workbench(
        origin=origin,
        web_root=ROOT / "apps/web/dist",
        database_url=stack.database,
        auth_url=stack.auth,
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
        online=online,
        default_model=default_model,
    )


def serve(
    stack: Stack,
    listener: socket.socket,
    engine: Engine,
    folder: Path,
    generation: str,
    ready: Callable[[], None],
) -> None:
    """使用已独占实例运行应用，监听就绪后通知父进程。启动和停机错误向上抛出。"""
    host, port = listener.getsockname()
    app = _app(stack, f"http://{host}:{port}", engine)
    notified = False
    renew_at = time.time() + SERVICE_SECONDS // 2

    async def tick() -> None:
        nonlocal notified, renew_at
        # 独立 GoTrue 的密码授权不经 API 网关。仅存储客户端持有短期服务令牌。
        if time.time() >= renew_at:
            app.state.storage = SupabaseStorage(stack.storage, stack.token("service_role"))
            renew_at = time.time() + SERVICE_SECONDS // 2
        if (folder / STOP).exists() and read_private(folder / STOP) == generation:
            server.should_exit = True
        elif not notified:
            ready()
            notified = True

    config = uvicorn.Config(
        app,
        access_log=False,
        log_config=None,
        proxy_headers=False,
        ws="none",
        timeout_graceful_shutdown=30,
        timeout_notify=1,
        callback_notify=tick,
    )
    server = uvicorn.Server(config)
    server.run(sockets=[listener])
