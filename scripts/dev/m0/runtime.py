# 核验 M0 独占前提、证据与脱敏样本，管理本轮进程和事件管道。
# 不自行批准实测，不读取宿主环境文件，不把样本、身份或异常内容写入输出。
import base64
import hashlib
import json
import os
import re
import select
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic, monotonic_ns
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SAMPLE = Path("sample_data/tender_sample_01.md")
SAMPLE_HASH = "83103d9abdb7b371b621db7f187cef009b238e1c07a2d1387d8e88d6935327f5"
COMMIT = "29eacede0b60be1d4943f53ab40854d55a207ffd"
ENGINES = {"paddleocr", "rapidocr-onnxruntime"}
ASSETS = {
    "index.html",
    *(f"assets/{name}.js" for name in ("bootstrap", "modules", "dsh-ui", "client", "host")),
}
MAX_PACKET = 65536
HASH = re.compile("[0-9a-f]{64}")
BLOCKED = 2
SHUTDOWN_SECONDS = 3
PULSE_SECONDS = 5
type Process = subprocess.Popen[bytes]


class Missing(Exception):
    """只使用固定文案标记尚未核实的前提。"""


def require(valid: bool, reason: str) -> None:
    """检查显式条件，成功无返回，失败以固定原因抛 Missing。"""
    if not valid:
        raise Missing(reason)


def exclusive() -> None:
    """检查操作者传入的测量授权，无返回，缺前置或独占标记抛 Missing。"""
    require(
        os.getenv("M0_PREVIOUS") == "P2" and os.getenv("M0_EXCLUSIVE") == "P3",
        "需先通过 P1、P2 并取得 P3 独占通知",
    )
    require(not sys.flags.optimize, "需启用全部断言")


def digest(value: bytes) -> str:
    """返回给定本地字节的 SHA-256 摘要，无业务异常。"""
    return hashlib.sha256(value).hexdigest()


def tree_hash(root: Path) -> str:
    """按文件名及逐文件摘要计算离线目录指纹。目录空或含链接时抛 Missing。"""
    manifest: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "离线包不得包含符号链接")
        if path.is_file():
            with path.open("rb") as stream:
                manifest[path.relative_to(root).as_posix()] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    require(bool(manifest), "缺少离线运行文件")
    return digest(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode())


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Job(Record):
    id: str = Field(pattern="^[0-9a-f]{64}$")
    kind: Literal["scan", "convert"]
    queued: int
    started: int
    progress: int
    finished: int
    failures: int
    retries: int
    deduplicated: bool
    resumed: bool
    status: Literal["completed"]


class Jobs(Record):
    submitted: list[str]
    jobs: list[Job]


class Browser(Record):
    interactions: list[tuple[int, int]]
    concurrency: Literal[1, 2]


class Score(Record):
    package: str
    version: str = Field(min_length=1)
    platform: Literal["linux/arm64"]
    manifest: str
    scan: str
    fields: int = Field(gt=0)
    matched: int = Field(ge=0)
    elapsed_ms: int = Field(gt=0)
    peak_bytes: int = Field(gt=0)


class Approval(Record):
    # 由统筹对照原始证据后在仓库外生成，传入的摘要必须取自同一次核准。
    commit: str
    builds: list[str]
    p2: str
    assets: dict[str, str]
    browser: str
    driver: str | None = None
    selected: str
    comparisons: dict[str, Score]

    @model_validator(mode="after")
    def check_evidence(self) -> "Approval":
        """核对两轮记录和同图对照，返回本记录，缺项抛 Missing。"""
        require(
            self.commit == COMMIT and len(set(self.builds)) == len(self.builds) == 2,
            "缺双轮构建证据",
        )
        require(set(self.assets) == ASSETS, "缺少六项已核验前端构建产物")
        require(set(self.comparisons) == ENGINES and self.selected in ENGINES, "缺候选对照或选型")
        values = [*self.builds, self.p2, self.browser, *self.assets.values()]
        if self.driver is not None:
            values.append(self.driver)
        for name, record in self.comparisons.items():
            values.extend([record.manifest, record.scan])
            require(record.package == name and record.matched <= record.fields, "候选实测记录不符")
        require(all(HASH.fullmatch(val) for val in values), "证据摘要格式无效")
        require(
            len({(item.scan, item.fields) for item in self.comparisons.values()}) == 1,
            "对照扫描件不一致",
        )
        return self


class Start(Record):
    users: Literal[1, 2]
    sample: str
    report: str


def verified_report(raw: bytes) -> Approval:
    """按独立传入的核准摘要读取证据，返回合格记录，缺失或不一致抛 Missing。"""
    require(digest(raw) == os.getenv("M0_REPORT_SHA256"), "缺核准报告摘要或报告已变化")
    return Approval.model_validate_json(raw)


def read_start() -> tuple[Approval, int]:
    """从私有标准输入取核准记录和样本，返回实测条件，输入不符抛 Missing。"""
    exclusive()
    packet = Start.model_validate_json(sys.stdin.buffer.readline(MAX_PACKET))
    report = verified_report(base64.b64decode(packet.report, validate=True))
    sample = base64.b64decode(packet.sample, validate=True)
    require(digest(sample) == SAMPLE_HASH, "样本校验失败")
    with SAMPLE.open("xb") as file:
        file.write(sample)
    return report, packet.users


def emit(value: object) -> None:
    """向测量驱动写入一条脱敏事件，无业务异常。"""
    print(json.dumps(value, separators=(",", ":")), flush=True)


def _control(frame: bytes, seconds: int, monitor: Process | None) -> None:
    deadline = monotonic() + seconds
    for byte in frame:
        while not select.select([sys.stdin], [], [], min(1, max(0, deadline - monotonic())))[0]:
            require(monotonic() < deadline, "文档握手超时")
            require(monitor is None or monitor.poll() is None, "实验子进程提前退出")
        require(monitor is None or monitor.poll() is None, "实验子进程提前退出")
        require(monotonic() < deadline, "文档握手超时")
        require(os.read(sys.stdin.fileno(), 1) == bytes([byte]), "文档握手乱序")


def barrier(phase: str, expected: str, monitor: Process | None = None) -> None:
    """发出阶段事件并等待指定信号，无返回。乱序、断流或受监进程退出时抛 Missing。"""
    emit({"phase": phase})
    if os.getenv("M0_CLIENT_SYNC") == "1" and phase in {"ready", "done"}:
        _control(b"clock\n", 30, monitor)
        emit({"clockNs": str(monotonic_ns())})
        _control((expected + "\n").encode(), 60, monitor)
        return
    if monitor is not None:
        while not select.select([sys.stdin.buffer], [], [], 1)[0]:
            require(monitor.poll() is None, "实验子进程提前退出")
        require(monitor.poll() is None, "实验子进程提前退出")
    require(sys.stdin.buffer.readline(32) == (expected + "\n").encode(), "实验驱动中断或顺序错误")


def document_events(doc: Process, web: Process, meter: Process) -> Iterator[bytes]:
    """读取文档管道中完整的事件行，同时监看另外两个进程，超时、断流或乱序抛 Missing。"""
    if doc.stdout is None or web.stdout is None or meter.stdout is None:
        raise Missing("缺少采样管道")
    # ready 已握手，浏览器和采样器在终包前应保持静默。按块读，半行不会遮住另一路退出。
    inputs = [doc.stdout, web.stdout, meter.stdout]
    pending = b""
    deadline = monotonic() + 2 * PULSE_SECONDS
    while True:
        remaining = deadline - monotonic()
        require(remaining > 0, "实测进度中断")
        ready, _, _ = select.select(inputs, [], [], remaining)
        require(bool(ready), "实测进度中断")
        require(ready == [doc.stdout], "浏览器或采样器提前退出或输出乱序")
        chunk = os.read(doc.stdout.fileno(), MAX_PACKET - len(pending))
        require(bool(chunk), "文档任务意外断开")
        pending += chunk
        while b"\n" in pending:
            line, _, pending = pending.partition(b"\n")
            deadline = monotonic() + 2 * PULSE_SECONDS
            require(not pending or json.loads(line) != {"phase": "done"}, "文档终包乱序")
            yield line
        require(len(pending) < MAX_PACKET, "文档任务事件过长")


def stop_child(child: Process) -> None:
    """停止本轮直接子进程并限时回收，超时升级为强制退出并报告未验证。"""
    if child.poll() is not None:
        return
    interrupted = isinstance(sys.exception(), (KeyboardInterrupt, SystemExit))
    # 管道已发送 EOF，先给驱动留出自行退出和回收其资源的时间。
    if child.stdin is not None and child.stdin.closed:
        try:
            child.wait(timeout=SHUTDOWN_SECONDS)
            return
        except subprocess.TimeoutExpired:
            child.terminate()
    else:
        child.terminate()
    try:
        child.wait(timeout=SHUTDOWN_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(timeout=SHUTDOWN_SECONDS)
        if not interrupted:
            raise Missing("实验子进程超时，已强制结束") from None


def _close_group(child: Process) -> None:
    # 每个入口独占新会话，回收同组残留的驱动或转换进程，不向调用者的进程组发信号。
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        return


@contextmanager
def owned_process(
    command: list[str], env: dict[str, str] | None = None, *, pipes: bool = True
) -> Iterator[Process]:
    """为受控命令创建独立会话并返回子进程，离开作用域时清理，启动或回收失败上抛。"""
    channel = subprocess.PIPE if pipes else subprocess.DEVNULL
    child = subprocess.Popen(
        command,
        stdin=channel,
        stdout=channel,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    with ExitStack() as stack:
        if child.stdout is not None:
            stack.callback(child.stdout.close)
        stack.callback(_close_group, child)
        stack.callback(stop_child, child)
        if child.stdin is not None:
            stack.callback(child.stdin.close)
        yield child


def _interrupt(signum: int, frame: object) -> None:
    raise SystemExit(128 + signum)


def guarded(action: Callable[[], int]) -> int:
    """运行独占入口，返回退出码，未验证或异常一律返回 2 且不输出原始异常。"""
    previous = signal.signal(signal.SIGTERM, _interrupt)
    try:
        exclusive()
        return action()
    except Missing as exc:
        print(f"未验证：{exc}", file=sys.stderr)
    except Exception:
        print("未验证：实验输入、运行依赖或实际输出不符合要求", file=sys.stderr)
    finally:
        signal.signal(signal.SIGTERM, previous)
    return BLOCKED
