# 本地进程入口，装配拒绝优先的鉴权、接口和可选构建产物。
# 不创建样例身份，不加载默认文档，不提供任意文件访问或测试路由。
import logging
import os
import stat
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from apps.api.domain.anchors import MemberSession
from apps.api.domain.authoring import Author
from apps.api.domain.layouts import Renderer
from apps.api.domain.library import Documents, Embedder
from apps.api.domain.matches import Advisor, Sheets
from apps.api.domain.ports import PreviewSource
from apps.api.domain.review import Finalizer, Reviewer
from apps.api.domain.tenders import Extractor, Splitter
from apps.api.routers import health, preview
from apps.api.routers.schemas import error_response
from apps.api.services.preview import Failure, PreviewError, PreviewService

_LOG = logging.getLogger(__name__)
_LOCAL_ORIGIN = "http://127.0.0.1:8000"
_WEB_PATHS = {
    "/": "index.html",
    "/assets/bootstrap.js": "assets/bootstrap.js",
    "/assets/modules.js": "assets/modules.js",
    "/assets/dsh-ui.js": "assets/dsh-ui.js",
    "/assets/client.js": "assets/client.js",
    "/assets/host.js": "assets/host.js",
}
_SECURITY_HEADERS = {
    "Cache-Control": "private, no-store",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; connect-src 'self'; img-src data:; "
        "style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def _load_asset(root: Path, relative: str) -> bytes:
    # 仅从固定映射读取一次，打开文件及父目录时均不跟随符号链接。
    file = root / relative
    parent = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        descriptor = os.open(file.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(descriptor, "rb") as source:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise ValueError("构建文件不可用，请检查本地构建目录。")
            return source.read()
    finally:
        os.close(parent)


def _mount_web(application: FastAPI, root: Path) -> None:
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise ValueError("构建目录无效，请指定本机目录的绝对路径。")
    try:
        assets = {path: _load_asset(root, name) for path, name in _WEB_PATHS.items()}
    except OSError:
        raise ValueError("构建文件不可用，请检查本地构建目录。") from None

    async def asset(request: Request) -> Response:
        """按固定路由返回已鉴权构建产物，不接收文件名参数，无业务异常。"""
        path = request.url.path
        media = "text/html" if path == "/" else "text/javascript"
        return Response(assets[path], media_type=media)

    for path in assets:
        application.add_api_route(path, asset, methods=["GET"], include_in_schema=False)


async def _guard(request: Request, service: PreviewService, origin: str) -> None:
    if request.url.path != "/health" or request.method != "GET":
        request.state.session_id = await preview.authenticate(request, origin, service)
    # 不允许编码路径与静态清单产生第二种映射。两个 GET 均无请求体。
    if request.scope["raw_path"] != request.url.path.encode("utf-8"):
        raise PreviewError(Failure.INVALID_REQUEST)
    async for chunk in request.stream():
        if chunk:
            raise PreviewError(Failure.INVALID_REQUEST)


async def _validation_error(request: Request, exc: Exception) -> Response:
    if not isinstance(exc, RequestValidationError):
        return error_response(Failure.SERVICE_UNAVAILABLE)
    for error in exc.errors():
        if error["loc"] == ("query", "revision"):
            return error_response(Failure.INVALID_REQUEST, "revision")
        if error["loc"] == ("query", "anchorId"):
            return error_response(Failure.INVALID_REQUEST, "anchorId")
        if error["loc"] == ("path", "id"):
            return error_response(Failure.INVALID_REQUEST, "id")
    return error_response(Failure.INVALID_REQUEST)


async def _http_error(request: Request, exc: Exception) -> Response:
    return error_response(Failure.FORBIDDEN)


def create_app(
    *,
    sessions: Mapping[str, MemberSession] | None = None,
    previews: PreviewSource | None = None,
    origin: str = _LOCAL_ORIGIN,
    web_root: Path | str | None = None,
) -> FastAPI:
    """装配服务端会话、预览源、回环源和可选构建目录。返回应用，配置错误抛 ValueError。"""
    location = urlsplit(origin)
    if location.hostname not in {"127.0.0.1", "localhost", "::1"} or not location.port:
        raise ValueError("请使用带端口的本机回环地址。")
    if location.username is not None or origin != f"http://{location.netloc}":
        raise ValueError("请仅指定本机回环源。")
    application = FastAPI(
        version="0.1.0", openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False
    )
    service = PreviewService({} if sessions is None else sessions, previews)
    application.state.preview_service = service
    application.add_exception_handler(RequestValidationError, _validation_error)
    application.add_exception_handler(HTTPException, _http_error)

    @application.middleware("http")
    async def protect(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            await _guard(request, service, origin)
            response = await call_next(request)
        except PreviewError as exc:
            response = error_response(exc.code)
        except Exception:
            # 文档、请求及框架异常都可能含敏感信息，边界只记录预定义事件。
            _LOG.error('{"event":"service_unavailable"}')
            response = error_response(Failure.SERVICE_UNAVAILABLE)
        response.headers.update(_SECURITY_HEADERS)
        return response

    application.include_router(health.router)
    application.include_router(preview.router)
    if web_root is not None:
        _mount_web(application, Path(web_root))
    return application


def create_workbench(
    *,
    origin: str = _LOCAL_ORIGIN,
    web_root: Path | None = None,
    database_url: str = "",
    auth_url: str = "",
    anon: str = "",
    storage_url: str = "",
    storage_token: str = "",
    documents: Documents | None = None,
    embedder: Embedder | None = None,
    splitter: Splitter | None = None,
    extractor: Extractor | None = None,
    sheets: Sheets | None = None,
    advisor: Advisor | None = None,
    author: Author | None = None,
    renderer: Renderer | None = None,
    reviewer: Reviewer | None = None,
    finalizer: Finalizer | None = None,
) -> FastAPI:
    """装配本机工作台。输入回环地址、构建根及私有适配配置，非法地址或资产直接拒绝。"""
    from apps.api.clients.auth import SupabaseAuth
    from apps.api.clients.storage import SupabaseStorage
    from apps.api.repositories.database import Postgres
    from apps.api.services.sessions import Sessions

    _origin_only(origin)
    application = _workbench()
    database = Postgres(database_url)
    application.state.database = database
    application.state.storage = SupabaseStorage(storage_url, storage_token)
    application.state.documents = documents
    application.state.embedder = embedder
    application.state.splitter = splitter
    application.state.extractor = extractor
    application.state.sheets = sheets
    application.state.advisor = advisor
    application.state.author = author
    application.state.renderer = renderer
    application.state.reviewer = reviewer
    application.state.finalizer = finalizer
    application.state.sessions = Sessions(database, SupabaseAuth(auth_url, anon))
    application.state.origin = origin
    _workbench_assets(application, web_root)
    _protect_workbench(application)
    _register_workbench(application)
    return application


def _origin_only(origin: str) -> None:
    location = urlsplit(origin)
    if location.hostname not in {"localhost", "127.0.0.1", "::1"} or not location.port:
        raise ValueError("请使用本机回环服务。")
    if origin != f"http://{location.netloc}" or location.username is not None:
        raise ValueError("请核对本地访问地址。")


def _register_workbench(application: FastAPI) -> None:
    from apps.api.routers import (
        addenda,
        assets,
        contract,
        exports,
        history,
        jobs,
        layouts,
        matches,
        outlines,
        prices,
        projects,
        reviews,
        sections,
        sessions,
        settings,
        shell,
        tenders,
    )

    for module in (
        sessions,
        projects,
        settings,
        jobs,
        layouts,
        reviews,
        exports,
        shell,
        assets,
        history,
        tenders,
        addenda,
        matches,
        outlines,
        sections,
        prices,
    ):
        application.include_router(module.router)
    contract.describe(application)


def _workbench_assets(application: FastAPI, web_root: Path | None) -> None:
    files = {*(_WEB_PATHS.keys() - {"/"}), "/assets/theme.css", "/assets/login.js"}
    if web_root is not None and (
        not web_root.is_absolute() or not web_root.is_dir() or web_root.is_symlink()
    ):
        raise ValueError("请指定本机构建目录。")
    application.state.assets = (
        {}
        if web_root is None
        else {Path(name).name: _load_asset(web_root, name[1:]) for name in files}
    )


def _protect_workbench(application: FastAPI) -> None:
    from apps.api.routers import errors, shell
    from apps.api.services.access import BusinessError, Code

    application.add_exception_handler(BusinessError, errors.reject)
    application.add_exception_handler(RequestValidationError, errors.reject)
    application.add_exception_handler(HTTPException, errors.reject)

    @application.middleware("http")
    async def protect(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            response = await shell.guard(request, call_next)
        except Exception:
            _LOG.error('{"event":"workbench_unavailable"}')
            response = errors.problem(Code.OFFLINE)
        response.headers.update({**_SECURITY_HEADERS, "Content-Security-Policy": shell.SECURITY})
        return response

    @application.get("/health")
    def readiness() -> dict[str, str]:
        """只报告应用已启动，不返回依赖配置。"""
        return {"status": "ok"}


app = create_app()


def _workbench() -> FastAPI:
    return FastAPI(
        title="智能标书工作台",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
