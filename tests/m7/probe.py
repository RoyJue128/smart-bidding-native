"""在正式适配器边界仅观测最小输入、真实成品和任务完成顺序。
故障夹具只在临时栈显式开启，不把账号、正文、决定或文件写入日志。
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from queue import Queue
from threading import Event

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from apps.api.clients.documents.finalize import LocalFinalizer
from apps.api.clients.offline import OfflineReviewer
from apps.api.domain.authoring import Issue
from apps.api.domain.layouts import Extraction
from apps.api.domain.review import CheckSummary, FinalFiles, Notice
from scripts.dev.local_stack import Stack
from tests.m5.observer import Monitor
from tests.m6.probe import WAIT, Gate
from tests.m7.wire import CHECKS, Archive


@dataclass(frozen=True, repr=False)
class Pair:
    source: str
    files: FinalFiles
    notices: tuple[Notice, ...]


class Probe(Monitor):
    """转调离线技能与无网转换。以事件同步提交、租约和查询，无固定等待。"""

    def __init__(self, stack: Stack) -> None:
        super().__init__()
        self.stack = stack
        self.reviewer = OfflineReviewer()
        self.finalizer = LocalFinalizer()
        self.briefs: list[tuple[CheckSummary, ...]] = []
        self.calls: list[tuple[Issue, ...]] = []
        self.pairs: list[Pair] = []
        self.results: list[Extraction] = []
        self.gates: Queue[Gate] = Queue()
        self.closing: Gate | None = None
        self.browser = False
        self.archives: Queue[Archive] = Queue()
        self.queried = Event()
        self.fail_once = False

    def scan(self, issues: tuple[Issue, ...]) -> tuple[str, ...]:
        """仅记录同序位置代号和缺失、冲突类别，复用原技能边界校验。"""
        self.calls.append(issues)
        return super().scan(issues)

    def brief(self, checks: tuple[CheckSummary, ...]) -> str:
        """限制简报为五类统计，无章节、证据、正文、身份或金额字段。"""
        self._require(tuple(row.kind for row in checks) == CHECKS)
        self._require(
            all(type(c) is CheckSummary and c.open >= c.red >= 0 and c.closed >= 0 for c in checks)
        )
        self.briefs.append(checks)
        result = self.reviewer.brief(checks)
        if self.browser:
            self._require(self.queried.wait(WAIT))
        return result

    def finalize(self, docx: bytes, notices: tuple[Notice, ...]) -> FinalFiles:
        """实际生成两份文件，检查点故障仅抛错，不向服务返回任何模拟文件。"""
        result = self.finalizer.finalize(docx, notices)
        self.pairs.append(Pair(sha256(docx).hexdigest(), result, notices))
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("本机验收中断")
        return result

    def inspect(self, docx: bytes, pdf: bytes, notices: tuple[Notice, ...]) -> Extraction:
        """复验必须使用刚才生成的原件，两份成品齐全后才允许尝试发布。"""
        item = self.pairs[-1]
        self._require(item.files == FinalFiles(docx, pdf) and item.notices == notices)
        result = self.finalizer.inspect(docx, pdf, notices)
        self.results.append(result)
        if self.browser:
            self._require(self.queried.wait(WAIT))
        if self.closing:
            gate = self.gates.get_nowait()
            gate.entered.set()
            self._require(gate.release.wait(WAIT))
        return result

    @contextmanager
    def hold(self, count: int = 1) -> Iterator[list[Gate]]:
        """仅阻塞本轮正式复验的返回，失败时释放全部线程。"""
        assert not self.closing
        gates = [Gate() for _ in range(count)]
        for gate in gates:
            self.gates.put(gate)
        self.closing = gates[0]
        try:
            yield gates
        finally:
            self.closing = None
            for gate in gates:
                gate.release.set()

    def _observe_archive(self, send: Send) -> Send:
        # 仅在演练器中旁读已发送的成功回执，不替换响应或阻塞页面跳转。
        content = bytearray()
        success = False

        async def record(message: Message) -> None:
            nonlocal success
            await send(message)
            if message["type"] == "http.response.start":
                success = message["status"] == 200
            if success and message["type"] == "http.response.body":
                content.extend(message.get("body", b""))
                if not message.get("more_body", False):
                    self.archives.put(Archive.model_validate_json(content))

        return record

    def observe(self, app: ASGIApp) -> ASGIApp:
        """以服务完成时间标记原请求退出。页面轮询先收到真实在途状态才释放。"""

        async def measured(scope: Scope, receive: Receive, send: Send) -> None:
            path = scope.get("path", "")
            writing = scope.get("method") == "POST"
            ending = self.closing if writing and path.endswith("/exports") else None
            if self.browser and writing and path.endswith(("/reviews", "/exports")):
                self.queried.clear()
            if self.browser and writing and path.endswith("/archives"):
                send = self._observe_archive(send)
            await app(scope, receive, send)
            if self.browser and not writing and path.startswith("/api/jobs/"):
                self.queried.set()
            if ending:
                ending.finished.set()

        return measured
