"""在真实装配器返回边界控制检查点与发布顺序。所有正常输出来自本机无网转换。
仅反例改内存 DOCX 或明确撤去实测证据。任务始终使用真实持久队列。
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from hashlib import sha256
from queue import Empty, Queue
from threading import Event
from typing import Literal

from apps.api.domain.layouts import Assembly, Extraction, Renderer

WAIT = 150
type Step = Literal["assemble", "inspect"]
type Fault = Literal["", "preflight", "conversion", "font", "config", "watermark", "pagination"]


@dataclass
class Gate:
    entered: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    finished: Event = field(default_factory=Event)


class Observed:
    """在隔离进程保存调用次数和摘要，按请求种类释放被控制的两次调用。"""

    def __init__(self, real: Renderer) -> None:
        self.real = real
        self.sources: list[Assembly] = []
        self.converted: list[str] = []
        self.results: list[Extraction] = []
        self.finished: Gate | None = None
        self.waiting: Queue[Gate] = Queue()
        self.step: Step | None = None
        self.fault: Fault = ""
        self.modify: Callable[[bytes], bytes] | None = None
        self.modified = 0
        self.polling = False
        self.polled = Event()

    @contextmanager
    def hold(self, step: Step, count: int = 1) -> Iterator[list[Gate]]:
        """在指定的真实调用返回之前暂停，异常时无条件释放，避免遗留任务。"""
        assert self.step is None
        self.step = step
        gates = [Gate() for _ in range(count)]
        self.waiting = Queue()
        for gate in gates:
            self.waiting.put(gate)
        self.finished = gates[0]
        try:
            yield gates
        finally:
            self.step = self.finished = None
            for gate in gates:
                gate.release.set()

    def _wait(self, name: Step) -> None:
        if name != self.step:
            return
        try:
            gate = self.waiting.get_nowait()
        except Empty:
            raise AssertionError("相同领取重复执行排版") from None
        gate.entered.set()
        if not gate.release.wait(WAIT):
            raise RuntimeError("验收未按期释放任务")

    def assemble(self, source: Assembly) -> bytes:
        """执行真实组装，必要时只在输入副本中引入一个事先声明的差异。"""
        self.sources.append(source)
        if self.fault == "preflight":
            raise RuntimeError("预排前失败对照")
        docx = self.real.assemble(source)
        if self.modify:
            docx = self.modify(docx)
            self.modified += 1
        if self.polling and not self.polled.wait(WAIT):
            raise RuntimeError("页面没有查询真实任务")
        self._wait("assemble")
        return docx

    def render(self, docx: bytes) -> bytes:
        """记录转换所用的实际 DOCX 摘要。仅指定故障时在检查点后抛错。"""
        self.converted.append(sha256(docx).hexdigest())
        if self.fault == "conversion":
            raise RuntimeError("本机转换失败对照")
        return self.real.render(docx)

    def inspect(self, docx: bytes, pdf: bytes) -> Extraction:
        """先独立完成生产复读，缺证反例仅撤去指定字段，不生成通过证明。"""
        result = self.real.inspect(docx, pdf)
        self.results.append(result)
        self._wait("inspect")
        if self.fault in {"watermark", "pagination"}:
            assert self.fault in result.checks
            return replace(result, checks=tuple(c for c in result.checks if c != self.fault))
        if self.fault == "font":
            return replace(result, actual_font="")
        if self.fault == "config":
            return replace(result, config=None)
        return result
