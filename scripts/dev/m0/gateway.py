# 仅在容器里装配真实 API 与页面。本机回环入口经本轮匿名管道转交八种 GET。
# 禁止任意目标、文件和请求体。会话只在本轮内存中流转，禁用访问日志。
import asyncio
import json
import secrets
import sys
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread

from fastapi import FastAPI
from starlette.types import Message, Scope

from scripts.dev.m0.runtime import (
    ASSETS,
    MAX_PACKET,
    Missing,
    Process,
    Record,
    digest,
    emit,
    guarded,
    read_start,
    require,
)

HOST = "127.0.0.1"
DIST = Path("/work/dist")
WINDOW = timedelta(minutes=10)
RESERVED = {3000, 3737, 5003, 8080, 8443, 55432}
ROUTES = {
    "/",
    *("/" + name for name in ASSETS if name.startswith("assets/")),
    *(f"/api/projects/project-01/previews?anchorId=anchor-0{n}&revision=1" for n in (1, 2)),
}
INPUTS = {"host", "cookie", "origin", "sec-fetch-mode", "sec-fetch-site", "referer"}
OUTPUTS = {
    "content-type",
    "content-security-policy",
    "cache-control",
    "x-content-type-options",
    "cross-origin-resource-policy",
    "referrer-policy",
}
MAX_BODY = 64 * 1024**2


def _application(origin: str, users: int) -> tuple[FastAPI, list[str]]:
    from apps.api.clients.documents.preview import LocalPreview
    from apps.api.domain.anchors import MemberSession
    from apps.api.main import create_app

    sessions = {
        secrets.token_urlsafe(32): MemberSession("org-01", alias, datetime.now(UTC) + WINDOW)
        for alias in ("M0-A", "M0-B")[:users]
    }
    pages = LocalPreview.from_sample(
        org_id="org-01", project_id="project-01", revision=1, stage=1, confirmed_through=0
    )
    app = create_app(sessions=sessions, previews=pages, origin=origin, web_root=DIST)
    return app, list(sessions)


class Request(Record):
    number: int
    target: str
    headers: dict[str, str]


class Reply(Record):
    number: int
    status: int
    headers: dict[str, str]
    size: int


def _allowed(request: Request, origin: str) -> bool:
    headers = request.headers
    return (
        request.target in ROUTES
        and headers.keys() <= INPUTS
        and "http://" + headers.get("host", "") == origin
        and headers.get("origin", origin) == origin
        and all(value.isprintable() for value in headers.values())
    )


async def _answer(app: FastAPI, request: Request) -> None:
    path, _, query = request.target.partition("?")
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "scheme": "http",
        "method": "GET",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "headers": [(k.encode(), v.encode("latin1")) for k, v in request.headers.items()],
    }
    body = bytearray()
    start: Message = {}
    supplied = False

    async def receive() -> Message:
        nonlocal supplied
        if supplied:
            await asyncio.Event().wait()
        supplied = True
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            start.update(message)
        else:
            require(message["type"] == "http.response.body", "响应类型无效")
            body.extend(message.get("body", b""))
            require(len(body) <= MAX_BODY, "响应超长")

    await app(scope, receive, send)
    headers = {k.decode(): v.decode() for k, v in start["headers"] if k.decode() in OUTPUTS}
    # 同一事件循环在头和正文之间不让出执行，任意完成顺序均由编号匹配。
    reply = Reply(number=request.number, status=start["status"], headers=headers, size=len(body))
    emit(reply.model_dump())
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


async def _serve(origin: str, users: int) -> None:
    app, members = _application(origin, users)
    emit([origin, members])
    async with asyncio.TaskGroup() as group:
        while True:
            line = await asyncio.to_thread(sys.stdin.buffer.readline, MAX_PACKET)
            if line == b"close\n":
                return
            require(line.endswith(b"\n"), "缺少完整的转发请求")
            request = Request.model_validate_json(line)
            require(_allowed(request, origin), "仅允许已核验的回环请求")
            group.create_task(_answer(app, request))


def main() -> int:
    """从容器私有管道读取核准输入，正常关闭返回 0，缺依据或产物不一致抛 Missing。"""
    report, users = read_start()
    for name in ASSETS:
        require(digest((DIST / name).read_bytes()) == report.assets[name], "静态资源已变化")
    port = json.loads(sys.stdin.buffer.readline(16))
    require(type(port) is int and 1024 <= port <= 65535 and port not in RESERVED, "回环端口无效")
    asyncio.run(_serve(f"http://{HOST}:{port}", users))
    return 0


type Result = tuple[Reply, bytes]


class Relay:
    """在私有管道中用请求号分派并发响应，不串行化两位用户的实际执行。"""

    def __init__(self, web: Process, origin: str) -> None:
        self.web = web
        self.origin = origin
        self.pending: dict[int, Future[Result]] = {}
        self.lock = Lock()
        self.cookies: set[str] = set()
        self.counter = 0
        self.failed = False

    def forward(self, target: str, headers: dict[str, str]) -> Result:
        """仅提交清单中一条无正文请求并返回对应服务响应，断流或超时拒绝。"""
        require(headers.get("cookie", "") in self.cookies, "非本轮会话")
        future: Future[Result] = Future()
        with self.lock:
            self.counter += 1
            request = Request(number=self.counter, target=target, headers=headers)
            data = request.model_dump_json().encode() + b"\n"
            require(_allowed(request, self.origin) and len(data) < MAX_PACKET, "拒绝非预览请求")
            if self.web.stdin is None or self.failed or len(self.pending) >= 16:
                raise Missing("容器通道不可用")
            self.pending[request.number] = future
            self.web.stdin.write(data)
            self.web.stdin.flush()
        return future.result(timeout=20)

    def dispatch(self) -> None:
        """从本轮服务分发受限响应，格式错误或提前退出时显式中止未完成请求。"""
        stream = self.web.stdout
        if stream is None:
            raise Missing("缺少服务通道")
        try:
            while line := stream.readline(MAX_PACKET):
                reply = Reply.model_validate_json(line)
                require(line.endswith(b"\n") and 0 <= reply.size <= MAX_BODY, "响应长度无效")
                require(reply.headers.keys() == OUTPUTS, "响应保护头缺失")
                require(all(v.isprintable() for v in reply.headers.values()), "响应头无效")
                body = stream.read(reply.size)
                require(len(body) == reply.size, "服务响应不完整")
                with self.lock:
                    self.pending.pop(reply.number).set_result((reply, body))
        except (OSError, ValueError, Missing, KeyError):
            self.failed = True
        finally:
            with self.lock:
                for future in self.pending.values():
                    future.set_exception(Missing("容器提前退出"))


def _handler(relay: Relay) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, format: str, *args: object) -> None:
            """禁止记录含请求信息的访问日志。"""

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            """拒绝时不回显原始请求或可缓存内容。"""
            self.send_response_only(code)
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            self.close_connection = True

        def do_GET(self) -> None:
            """只转交精确 GET 和鉴权相关头，拒绝歧义请求，异常不返回原始内容。"""
            try:
                require(not self.headers.defects, "请求头格式无效")
                require(self.requestline == f"GET {self.path} HTTP/1.1", "请求行不规范")
                headers: dict[str, str] = {}
                for key, value in self.headers.items():
                    name = key.lower()
                    require(name not in {"content-length", "transfer-encoding"}, "拒绝请求体")
                    require(name not in headers, "重复请求头")
                    if name in INPUTS:
                        headers[name] = value
                reply, body = relay.forward(self.path, headers)
            except (Missing, OSError, ValueError):
                self.send_error(403)
                return
            self.send_response_only(reply.status)
            for key, value in reply.headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(reply.size))
            self.end_headers()
            self.wfile.write(body)

    return Handler


@contextmanager
def loopback(web: Process, users: int) -> Iterator[bytes]:
    """仅本轮向本机暴露固定 GET。返回浏览器首帧，服务异常或通道未清空抛 Missing。"""
    from scripts.dev.m0.host_client import receive, send

    relay = Relay(web, "")
    with ThreadingHTTPServer((HOST, 0), _handler(relay)) as server:
        port = server.server_port
        require(port not in RESERVED, "回环端口保留")
        relay.origin = f"http://{HOST}:{port}"
        send(web, str(port).encode())
        first = receive(web, 129)
        origin, members = json.loads(first)
        require(origin == relay.origin and len(members) == users, "首帧来源或人数不符")
        relay.cookies = {"session=" + member for member in members}
        reader = Thread(target=relay.dispatch, daemon=True)
        listener = Thread(target=server.serve_forever, daemon=True)
        reader.start()
        listener.start()
        try:
            yield first[:-1]
        finally:
            relay.cookies.clear()
            server.shutdown()
            listener.join(timeout=2)
        send(web, b"close")
        require(web.wait(timeout=20) == 0, "页面服务异常退出")
        reader.join(timeout=2)
        require(not reader.is_alive() and not relay.pending and not relay.failed, "页面转发未完成")


if __name__ == "__main__":
    sys.exit(guarded(main))
