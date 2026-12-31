"""合成模型回环，按实际 HTTP 次序选取回包变体。仅记录技能、型号、条数和头校验。
只允许本机假凭据，不记录载荷，不连接外部模型。
"""

import gzip
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from apps.api.clients.deepseek import DeepSeek
from tests.deepseek_stub import Stub

_HOST = "127.0.0.1"
_FAKE = "loopback-only-synthetic"
_STATUS = {"failed": 503, "timeout": 504, "rate_limit": 429, "unauthorized": 401}
_VARIANTS = {
    "normal",
    "length",
    "rejected",
    "gzip",
    "fenced",
    "mixed",
    "numeric",
    "metadata",
    "truncated",
    "corrupt",
    "expanded",
    "trailing",
    "oversized",
    "identity",
    "unsupported",
    "multi",
    "short",
    *_STATUS,
}


@dataclass
class BatchStub(Stub):
    sizes: list[int] = field(default_factory=list)
    identity: list[bool] = field(default_factory=list)
    variants: tuple[str, ...] = ()


def _variant(raw: bytes, variant: str) -> bytes:
    if variant == "rejected":
        return b'{"choices":[]}'
    if variant not in {"mixed", "numeric", "metadata", "fenced", "length"}:
        return raw
    packet = json.loads(raw)
    message = packet["choices"][0]["message"]
    if variant in {"mixed", "numeric"}:
        rows = json.loads(message["content"])["candidates"]
        for row in rows:
            if row["cue"] == "unclassified":
                row.update(table="supply", section="sec-11", confidence=None)
            else:
                row["confidence"] = 62
        if variant == "mixed":
            rows.extend([{"ref": "outside"}, None])
        message["content"] = json.dumps({"candidates": rows})
    if variant == "length":
        packet["choices"][0]["finish_reason"] = "length"
    if variant == "metadata":
        packet.update(error=None)
        message.update(tool_calls=[], function_call=None, annotations=[{"type": "note"}])
    if variant == "fenced":
        message["content"] = " \n" + "```json\n" + message["content"] + "\n```\n"
    return json.dumps(packet).encode()


def _encode(raw: bytes, variant: str) -> tuple[str, bytes]:
    if variant == "expanded":
        return "gzip", gzip.compress(raw + b" " * 131072)
    if variant == "oversized":
        return "gzip", gzip.compress(raw) + bytes(131072)
    zipped = gzip.compress(raw)
    return {
        "gzip": ("gzip", zipped),
        "truncated": ("gzip", zipped[:-4]),
        "trailing": ("gzip", zipped + b"junk"),
        "multi": ("gzip", zipped + zipped),
        "corrupt": ("gzip", b"invalid"),
        "unsupported": ("br", raw),
        "identity": ("identity", raw),
    }.get(variant, ("", raw))


def _handler(stub: BatchStub) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            index = stub.attempts
            stub.attempts += 1
            if self.headers.get_all("Authorization") != ["Bearer " + _FAKE]:
                self.send_error(401)
                return
            stub.authenticated += 1
            stub.identity.append(self.headers.get_all("Accept-Encoding") == ["identity"])
            body = self.rfile.read(int(self.headers["Content-Length"]))
            entry = json.loads(json.loads(body)["messages"][1]["content"])
            stub.sizes.append(len(entry["data"].get("facts", ())))
            variant = stub.variants[index] if index < len(stub.variants) else "normal"
            encoding, reply = _encode(_variant(stub.response(body), variant), variant)
            self.send_response(_STATUS.get(variant, 200))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            if encoding:
                self.send_header("Content-Encoding", encoding)
            self.send_header("Content-Length", str(len(reply) + int(variant == "short")))
            self.end_headers()
            self.wfile.write(reply)

    return Handler


@contextmanager
def batch_stub(variants: tuple[str, ...] = ()) -> Iterator[BatchStub]:
    """每个变体只消费一次，未指定的后续请求正常响应。未知变体立即失败。"""
    if not set(variants) <= _VARIANTS:
        raise ValueError("未知回环变体")

    class Local(DeepSeek):
        def _connection(self) -> HTTPConnection:
            return HTTPConnection(_HOST, server.server_port, timeout=3)

    stub = BatchStub(Local(_FAKE), variants=variants)
    with ThreadingHTTPServer((_HOST, 0), _handler(stub)) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield stub
        finally:
            server.shutdown()
            thread.join()
