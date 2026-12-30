# 本机直接持有 Node 子进程，按测量器请求逐帧绑定客户端开销。
# 时钟仅通过本轮私有管道校准。原始耗时和容器采样结果保持各自口径。
import hashlib
import os
import re
import select
import signal
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, monotonic_ns

from scripts.dev.m0.runtime import MAX_PACKET, Approval, Missing, Process, owned_process, require

type Point = tuple[int, int, int]
type Clock = tuple[Point, Point]
type Frame = dict[str, int]
NS = 1_000_000
CPU = ("browserCpuMs", "driverCpuMs")
FIELDS = {*CPU, "browserRssBytes", "driverRssBytes", "browserProcesses"}
DRIVER = Path("scripts/dev/m0/browser.mjs")
NODE = Path("apps/web/build/runtime/bin/node")
SHELL = Path("chromium_headless_shell-1228/chrome-headless-shell-mac-arm64/chrome-headless-shell")


def _check_clock(clock: Clock) -> None:
    require(isinstance(clock, tuple) and len(clock) == 2, "缺负载前后校时")
    for point in clock:
        require(isinstance(point, tuple) and len(point) == 3, "时钟样本格式无效")
        require(all(type(t) is int and t >= 0 for t in point), "时钟读数无效")
        require(point[0] <= point[2], "往返时序无效")
    before, after = clock
    require(before[2] <= after[0] and before[1] < after[1], "两次校时顺序无效")


def conservative_window(start_ms: int, end_ms: int, clock: Clock) -> tuple[int, int]:
    """以两次往返包络收缩子进程毫秒区间，返回主机毫秒区间，无法证明正长度抛 Missing。"""
    _check_clock(clock)
    require(type(start_ms) is int and type(end_ms) is int, "时窗必须是整数毫秒")
    require(clock[0][1] // NS <= start_ms < end_ms <= clock[1][1] // NS, "时窗超出校时范围")
    low = min(sent - child for sent, child, _ in clock)
    high = max(received - child for _, child, received in clock)
    # 两端均截断到毫秒。采用最晚可能的起点与最早可能的终点，向内取整。
    latest = (start_ms + 1) * NS - 1 + high
    start = -(-latest // NS)
    end = (end_ms * NS + low) // NS
    require(0 <= start < end, "校时误差内无法确认重叠")
    return start, end


def send(child: Process, line: bytes) -> None:
    """发一条受限管道消息。断管或提前退出使本轮失败。"""
    if child.stdin is None or child.poll() is not None:
        raise Missing("实验进程提前退出")
    require(len(line) < MAX_PACKET and b"\n" not in line, "管道帧不完整")
    child.stdin.write(line + b"\n")
    child.stdin.flush()


def receive(child: Process, limit: int = MAX_PACKET, timeout: int = 60) -> bytes:
    """限时收一条完整应答，不预读下一帧。断管、超长或错序抛 Missing。"""
    if child.stdout is None:
        raise Missing("缺少实验应答管道")
    data = bytearray()
    deadline = monotonic() + timeout
    while len(data) < limit:
        left = deadline - monotonic()
        require(left > 0 and bool(select.select([child.stdout], [], [], left)[0]), "实验应答超时")
        chunk = os.read(child.stdout.fileno(), limit - len(data))
        require(bool(chunk), "实验进程断管")
        data.extend(chunk)
        if b"\n" in chunk:
            require(data.index(10) == len(data) - 1, "多余的实验应答")
            return bytes(data)
    raise Missing("实验应答超长")


def handshake(child: Process) -> Point:
    """一次往返返回主机发送、子进程读数、主机接收纳秒，非法应答抛 Missing。"""
    if child.stdout is None or select.select([child.stdout], [], [], 0)[0]:
        raise Missing("时钟请求前存在意外输出")
    sent = monotonic_ns()
    send(child, b"clock")
    line = receive(child, 64, 5)
    received = monotonic_ns()
    match = re.fullmatch(rb'\{"clockNs":[ \t]*"(0|[1-9][0-9]{0,19})"\}\n', line)
    if not match:
        raise Missing("时钟应答无效")
    return sent, int(match[1]), received


def _validate(frame: Frame, previous: Frame | None) -> None:
    if not isinstance(frame, dict) or set(frame) != FIELDS:
        raise RuntimeError("客户端计量缺项")
    if any(type(v) is not int or v < 0 for v in frame.values()) or frame["browserProcesses"] < 1:
        raise RuntimeError("客户端计量读数无效")
    if previous and any(frame[key] < previous[key] for key in CPU):
        raise RuntimeError("客户端累计 CPU 倒退")


def summarize_client(frames: list[dict[str, int]]) -> dict[str, int]:
    """返回独立的 RSS 峰值与窗口 CPU 增量，缺帧或错型抛 RuntimeError。共享页可能重复计数。"""
    if len(frames) < 3:
        raise RuntimeError("缺基线、负载帧或末帧")
    previous = None
    for frame in frames:
        _validate(frame, previous)
        previous = frame
    return {
        "samples": len(frames),
        "browserPeakRssBytes": max(f["browserRssBytes"] for f in frames),
        "driverPeakRssBytes": max(f["driverRssBytes"] for f in frames),
        **{key: frames[-1][key] - frames[0][key] for key in CPU},
    }


def _timeout(signum: int, frame: object) -> None:
    raise Missing("采样与握手合计超时")


@contextmanager
def control_window(start_ns: int) -> Iterator[None]:
    """从发出校时请求起共用 55 秒，为 Node 的 60 秒控制帧时限留余量。超时抛 Missing。"""
    limit = 55 - (monotonic_ns() - start_ns) / 1_000_000_000
    require(limit > 0, "控制帧时限已过")
    outer, _ = signal.getitimer(signal.ITIMER_REAL)
    budget = min(limit, outer) if outer else limit
    previous = signal.signal(signal.SIGALRM, _timeout)
    begin = monotonic()
    signal.setitimer(signal.ITIMER_REAL, budget)
    try:
        yield
        require(monotonic() - begin < budget, "采样与握手合计超时")
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        if outer:
            signal.setitimer(signal.ITIMER_REAL, max(0.001, outer - (monotonic() - begin)))


class Client:
    """仅在服务读数成功后的同步请求到来时采集本轮 Node 进程树。"""

    def __init__(self, driver: Process, meter: Process, initial: Point) -> None:
        self.initial = initial
        self.driver = driver
        self.meter = meter
        self.frames: list[Frame] = []

    def sample(self) -> None:
        """验证帧序后读取一次并回执同号 JSON，读数不可用或进程异常时中断。"""
        from scripts.dev.m0 import client_metrics

        line = receive(self.meter)
        match = re.fullmatch(rb'\{"clientFrame":[ \t]*(0|[1-9][0-9]*)\}\n', line)
        require(match is not None and int(match[1]) == len(self.frames), "客户端采样帧乱序")
        require(self.driver.poll() is None, "浏览器提前退出")
        frame = client_metrics.sample_client(self.driver.pid)
        _validate(frame, self.frames[-1] if self.frames else None)
        require(self.driver.poll() is None, "客户端采样期间进程退出")
        self.frames.append(frame.copy())
        send(self.meter, line[:-1])

    def finish(self, doc: Process) -> tuple[Frame, int]:
        """完成末帧汇总后关闭浏览器和文档进程，返回独立指标和原退出码，异常抛 Missing。"""
        result = summarize_client(self.frames)
        code = self.meter.wait(timeout=15)
        require(code in (0, 1, 2), "采样器异常退出")
        for child in (self.driver, doc):
            send(child, b"close")
            require(child.wait(timeout=20) == 0, "实验进程未正常结束")
        for child in (self.meter, self.driver, doc):
            if child.stdout is None or child.stdout.read(1):
                raise Missing("终包后存在额外输出")
        return result, code


def _verified(path: Path, expected: str | None) -> None:
    require(path.is_file() and not path.is_symlink(), "缺锁版浏览器或驱动")
    with path.open("rb") as source:
        require(hashlib.file_digest(source, "sha256").hexdigest() == expected, "浏览器或驱动已变化")


@contextmanager
def driver_process(approval: Approval, temp: str, first: bytes) -> Iterator[Process]:
    """直接持有本轮锁版 Node，返回已就绪进程。缺依据或浏览器异常抛 Missing。"""
    root = Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"])
    require(sys.platform == "darwin" and root.is_absolute(), "需本机 P1 浏览器目录")
    _verified(root / SHELL, approval.browser)
    _verified(DRIVER, approval.driver)
    env = {
        "HOME": temp,
        "TMPDIR": temp,
        "PLAYWRIGHT_BROWSERS_PATH": str(root),
        "M0_CLIENT_SYNC": "1",
        "M0_PREVIOUS": os.environ["M0_PREVIOUS"],
        "M0_EXCLUSIVE": os.environ["M0_EXCLUSIVE"],
    }
    with owned_process([str(NODE.absolute()), str(DRIVER.absolute())], env) as child:
        require(len(first) <= 128, "浏览器首帧超长")
        send(child, first)
        require(receive(child, 32, 60) == b"ready\n", "浏览器或真实页面未就绪")
        previous = os.environ.get("M0_CLIENT_SYNC")
        os.environ["M0_CLIENT_SYNC"] = "1"
        try:
            yield child
        finally:
            if previous is None:
                os.environ.pop("M0_CLIENT_SYNC", None)
            else:
                os.environ["M0_CLIENT_SYNC"] = previous
