# 同源工作台入口只发布白名单资源。登录页使用独立的公开 HTML 响应。
# 无效身份不能读取任何插件，HTML 导航失效时返回 401 并跳转登录。
import json
import re
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import RequestResponseEndpoint

from apps.api.routers.context import Context, Identifier, Number
from apps.api.routers.errors import problem
from apps.api.routers.sessions import COOKIE
from apps.api.services.access import BusinessError, Code
from apps.api.services.projects import open_project
from apps.api.services.sessions import Sessions

router = APIRouter(include_in_schema=False)
HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>智能标书工作台</title><link rel="stylesheet" href="/assets/theme.css">
<script defer src="/assets/bootstrap.js"></script><script defer src="/assets/modules.js"></script>
<script defer src="/assets/host.js"></script></head>
<body><div id="bid-preview"><div class="loading">正在加载工作台…</div></div></body></html>"""
LOGIN = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>登录 · 智能标书工作台</title><link rel="stylesheet" href="/login?asset=theme">
<script defer src="/login?asset=login"></script></head>
<body><main id="login">正在加载登录页…</main></body></html>"""
EXPIRED = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0;url=/login"><title>登录已失效</title></head>
<body><a href="/login">登录已失效，请重新登录。</a></body></html>"""
SECURITY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src data: 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


_LIBRARY_PATH = re.compile(r"/api/(?:knowledge-assets|history-bids)/[1-9][0-9]*")
_TENDER_PATH = re.compile(
    r"/api/projects/[1-9][0-9]*/(reviews|layouts|layout-previews|tables|previews|matches|outlines/1|sections|sections/[a-z0-9-]{1,64}/versions)"
)
_TENDER_UPLOAD = re.compile(r"/api/projects/[1-9][0-9]*/(?:tender-documents|addenda|price-imports)")
_LARGE_PUT = re.compile(r"/api/projects/[1-9][0-9]*/(?:prices|outlines/1|sections/[a-z0-9-]{1,64})")
_RECALCULATE = re.compile(r"/api/projects/[1-9][0-9]*/match-recalculations")
_UPLOADS = {"/api/projects", "/api/knowledge-assets", "/api/history-bids"}
_MAX_JSON = 4 * ((52428800 + 2) // 3) + 16384
_QUERIES = {
    "/api/knowledge-assets": {"keyword", "category"},
    "/api/history-bids": {"keyword", "source", "outcome"},
    "/api/retrievals": {"keyword", "kind", "limit"},
    "/login": {"asset"},
    "/api/projects": {"keyword", "status"},
    "/api/settings/records": {"kind", "days"},
}


def _origin(request: Request, expected: str) -> None:
    headers = request.headers
    host = headers.getlist("host")
    if len(host) != 1 or request.scope["scheme"] + "://" + host[0] != expected:
        raise BusinessError(Code.DENIED)
    allowed = [expected]
    sources = headers.getlist("origin")
    if (sources or request.method not in {"GET", "HEAD"}) and sources != allowed:
        raise BusinessError(Code.DENIED)
    if headers.getlist("sec-fetch-site") not in ([], ["none"], ["same-origin"]):
        raise BusinessError(Code.DENIED)
    refs = headers.getlist("referer")
    if len(refs) > 1:
        raise BusinessError(Code.DENIED)
    for value in refs:
        try:
            location = urlsplit(value)
        except ValueError:
            raise BusinessError(Code.DENIED) from None
        if f"{location.scheme}://{location.netloc}" != expected:
            raise BusinessError(Code.DENIED)


def _session_key(request: Request) -> str:
    headers = request.headers.getlist("cookie")
    if len(headers) > 1:
        raise BusinessError(Code.SESSION)
    if headers:
        pairs = headers[0].split(";")
        if sum(p.partition("=")[0].strip() == COOKIE for p in pairs) > 1:
            raise BusinessError(Code.SESSION)
    return request.cookies.get(COOKIE, "")


def _parameters(request: Request, path: str) -> None:
    if request.scope["raw_path"] != path.encode():
        raise BusinessError(Code.BAD)
    allowed = _QUERIES.get(path, set()) if request.method == "GET" else set()
    if (
        request.method == "GET"
        and path.endswith("/previews")
        and _LIBRARY_PATH.fullmatch(path[:-9])
    ):
        allowed = {"revision", "page"}
    if request.method == "GET" and (target := _TENDER_PATH.fullmatch(path)):
        allowed = {"revision", "anchorId"} if target[1] == "previews" else {"revision"}
        if target[1] == "layout-previews":
            allowed = {"revision", "page"}
    if request.method == "GET" and re.fullmatch(
        r"/api/projects/[1-9][0-9]*/exports/[1-9][0-9]*", path
    ):
        allowed = {"format"}
    params = request.query_params
    if set(params) - allowed or len(params.multi_items()) != len(params):
        raise BusinessError(Code.BAD)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise BusinessError(Code.BAD)
    return fields


def _json(request: Request, limit: int) -> None:
    types = request.headers.getlist("content-type")
    if len(types) != 1 or types[0].partition(";")[0].lower().strip() != "application/json":
        raise BusinessError(Code.FORMAT)
    lengths = request.headers.getlist("content-length")
    if len(lengths) != 1 or not lengths[0].isdigit() or len(lengths[0]) > 10:
        raise BusinessError(Code.BAD)
    if int(lengths[0]) > limit:
        raise BusinessError(Code.SIZE)


async def _payload(request: Request) -> None:
    path = request.scope["path"]
    upload = request.method == "POST" and (path in _UPLOADS or bool(_TENDER_UPLOAD.fullmatch(path)))
    edit = request.method in {"PATCH", "DELETE"} and _LIBRARY_PATH.fullmatch(path)
    if (request.method == "PUT" and _LARGE_PUT.fullmatch(path)) or (
        request.method == "POST" and _RECALCULATE.fullmatch(path)
    ):
        _json(request, 1048576)
    elif upload or edit or (request.method == "POST" and path.startswith("/api/projects/")):
        _json(request, _MAX_JSON if upload else 65536)
    if request.method not in {"POST", "PUT"} and not edit:
        async for part in request.stream():
            if part:
                raise BusinessError(Code.BAD)
        return
    # 在框架将同名字段合并前拒绝歧义写入。模型仍负责校验具体字段和类型。
    try:
        json.loads(await request.body(), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise BusinessError(Code.BAD) from None


async def guard(request: Request, call_next: RequestResponseEndpoint) -> Response:
    """检查同源性和有效成员后转交路由。未登录返回 401，非同源请求拒绝。"""
    try:
        path = request.scope["path"]
        key = _session_key(request)
        if path not in {"/login", "/health"}:
            sessions: Sessions = request.app.state.sessions
            request.state.session = await run_in_threadpool(sessions.resolve, key)
        _origin(request, request.app.state.origin)
        _parameters(request, path)
        await _payload(request)
        return await call_next(request)
    except BusinessError as error:
        document = request.headers.get(
            "sec-fetch-dest"
        ) == "document" or "text/html" in request.headers.get("accept", "")
        if (
            error.code == Code.SESSION
            and document
            and not request.scope["path"].startswith("/api/")
        ):
            return HTMLResponse(EXPIRED, status_code=401)
        return problem(error.code)


@router.get("/login")
def login(request: Request, asset: str = "") -> Response:
    """返回登录页或登录页所需的两个固定资源。无效标识拒绝。"""
    if not asset:
        return HTMLResponse(LOGIN)
    mapping = {"theme": "theme.css", "login": "login.js"}
    if asset not in mapping:
        raise BusinessError(Code.BAD)
    return _asset(request, mapping[asset])


def _asset(request: Request, name: str) -> Response:
    assets: dict[str, bytes] = request.app.state.assets
    if name not in assets:
        raise BusinessError(Code.DENIED)
    return Response(
        assets[name], media_type="text/css" if name.endswith(".css") else "text/javascript"
    )


@router.get("/assets/{name}")
def asset(request: Request, name: str) -> Response:
    """按固定清单返回受保护资源，未知名称拒绝。"""
    return _asset(request, name)


@router.get("/")
def home() -> Response:
    """登录后跳转工作区，无业务输入或异常。"""
    return RedirectResponse("/projects")


@router.get("/projects")
@router.get("/settings")
@router.get("/kb")
@router.get("/history-bids")
def shell() -> Response:
    """返回已认证的工作台主框架，无请求参数。"""
    return HTMLResponse(HTML)


@router.get("/projects/{identifier}")
def project(ctx: Annotated[Context, Depends()], identifier: Identifier) -> Response:
    """按项目号装载工作区，跨组织时拒绝。"""
    open_project(ctx.db, ctx.actor, identifier)
    return shell()


@router.get("/projects/{identifier}/stages/{number}")
def stage(ctx: Annotated[Context, Depends()], identifier: Identifier, number: Number) -> Response:
    """直达链接使用相同的后端门禁，前置未完时拒绝。"""
    open_project(ctx.db, ctx.actor, identifier, number)
    return shell()
