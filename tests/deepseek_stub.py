"""供本机试验装配的回环 HTTP 替身，仅接受内置假凭据，按请求临时代号生成合成应答。
不读取环境、不请求模型、不写正文或访问日志。测试可检查内存中的匿名请求。
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import sleep
from uuid import UUID, uuid4

from apps.api.clients.deepseek import DeepSeek
from apps.api.domain.online import Outcome

_FAKE = "local-only-test-credential"
_HOST = "127.0.0.1"
_ANSWER = "请对照当前阶段的问题清单逐项核对原文。"
_TEXT = {
    "assistant-message": _ANSWER,
    "gap-remediation-advisor": "请核对当前条款并补充缺失的证明材料。",
    "deviation-table-draft": "技术参数差异待核，请核对原厂证据。",
    "section-draft-writer": "本章列明实施范围和验收依据。【待补充：有效依据】",
    "supervisor-review-brief": "请优先核对待处理项并复查原文。",
}


def _sample(skill: str, facts: dict[str, list[dict[str, str]]]) -> object:
    if skill == "tender-clause-extract":
        return {
            "candidates": [
                {"ref": row["ref"], "cue": row["cue"], "confidence": "72.00"}
                for row in facts["facts"]
            ]
        }
    if skill == "consistency-and-placeholder-scan":
        return {"hints": [{**item, "text": "请核对标记位置的依据。"} for item in facts["issues"]]}
    if skill == "outline-planner":
        parents = {r["category"]: r["ref"] for r in facts["roots"]}
        nodes: list[dict[str, object]] = []
        for score in facts["scores"]:
            root = parents.get(score["category"], parents.get("general"))
            if root:
                nodes.append(
                    {
                        "ref": f"n{len(nodes) + 1}",
                        "parent": root,
                        "title": "技术响应与核对依据",
                        "scores": [score["ref"]],
                        "assets": score["assets"],
                    }
                )
        return {"nodes": nodes}
    return {"text": _TEXT[skill]}


@dataclass
class Stub:
    client: DeepSeek
    calls: list[str] = field(default_factory=list)
    requests: list[tuple[str, str]] = field(default_factory=list)
    inspect: Callable[[bytes], bool] | None = field(default=None, repr=False)
    paths: list[str] = field(default_factory=list)
    status: int = 200
    body: bytes | None = field(default=None, repr=False)
    content: str | None = field(default=None, repr=False)
    delay: float = 0
    location: str = ""
    authenticated: int = 0
    attempts: int = 0

    def response(self, body: bytes) -> bytes:
        """解析假请求并给出结构化模拟，故障样本可覆盖整包或内层。"""
        packet = json.loads(body)
        request = json.loads(packet["messages"][1]["content"])
        skill = request["skill"]
        self.calls.append(skill)
        self.requests.append((skill, packet["model"]))
        if self.inspect is not None and not self.inspect(body):
            return b"{}"
        if self.body is not None:
            return self.body
        text = self.content
        if text is None:
            text = json.dumps(_sample(skill, request["data"]), ensure_ascii=False)
        reply = {"role": "assistant", "content": text}
        wrapper = {"choices": [{"index": 0, "finish_reason": "stop", "message": reply}]}
        return json.dumps(wrapper, ensure_ascii=False).encode()


def _handler(stub: Stub) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_POST(self) -> None:
            stub.attempts += 1
            stub.paths.append(self.path)
            if self.headers.get_all("Authorization") != ["Bearer " + _FAKE]:
                self.send_error(401)
                return
            stub.authenticated += 1
            if self.headers.get_content_type() != "application/json":
                self.send_error(415)
                return
            result = stub.response(self.rfile.read(int(self.headers["Content-Length"])))
            if stub.delay:
                sleep(stub.delay)
            try:
                self.send_response(stub.status)
                if stub.location:
                    self.send_header("Location", stub.location)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(result)))
                self.end_headers()
                self.wfile.write(result)
            except (BrokenPipeError, ConnectionResetError):
                # 超时测试的调用端已关闭连接，不能打印包含载荷的堆栈。
                self.close_connection = True

    return Handler


@contextmanager
def deepseek_stub(
    *, model: str | None = None, base: str | None = None, timeout: float = 3
) -> Iterator[Stub]:
    """启动随机回环端口，返回可注入的 client 和收到的请求。配置不合规时按正式逻辑拒绝。"""

    class Local(DeepSeek):
        def _connection(self) -> HTTPConnection:
            return HTTPConnection(_HOST, server.server_port, timeout=timeout)

    env = {"DEEPSEEK_API_KEY": _FAKE}
    if model is not None:
        env["DEEPSEEK_MODEL"] = model
    if base is not None:
        env["DEEPSEEK_BASE_URL"] = base
    client = Local.from_env(env)
    assert isinstance(client, Local)
    stub = Stub(client)
    with ThreadingHTTPServer((_HOST, 0), _handler(stub)) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield stub
        finally:
            server.shutdown()
            thread.join()


@dataclass
class Ledger:
    """单测用假台账，验证调用前后顺序与单次回执，不提供真实授权。"""

    stub: Stub
    started: list[tuple[UUID, str, int]] = field(default_factory=list)
    finished: list[tuple[UUID, Outcome]] = field(default_factory=list)
    start_error: Exception | None = None
    finish_error: Exception | None = None

    def before(self, skill: str, batch: int = 1) -> UUID:
        """校验尚未发送，返回本次编号或抛预设异常。"""
        assert self.stub.attempts == len(self.started) == len(self.finished)
        if self.start_error:
            raise self.start_error
        request = uuid4()
        self.started.append((request, skill, batch))
        return request

    def finish(self, request: UUID, status: Outcome) -> None:
        """检查回执与请求一一绑定，必要时注入终账失败。"""
        assert len(self.started) == len(self.finished) + 1
        assert self.started[-1][0] == request
        self.finished.append((request, status))
        if self.finish_error:
            raise self.finish_error
