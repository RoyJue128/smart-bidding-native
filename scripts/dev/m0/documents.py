# 隔离实验中的单并发扫描和转换，记录实际任务时序、重复提交与断点恢复。
# 所有临时文件都在容器内存目录，既不写业务台账也不接触上传文件。
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic_ns
from typing import Literal

import pymupdf

from scripts.dev.m0.ocr import FIELDS, Detector, detector, scans, verified_engine
from scripts.dev.m0.runtime import (
    PULSE_SECONDS,
    SAMPLE,
    Approval,
    barrier,
    digest,
    emit,
    guarded,
    owned_process,
    read_start,
    require,
)

OPEN_DOCUMENT: Callable[[str], pymupdf.Document] = pymupdf.open
OFFICE_TIMEOUT = 180
NANOSECONDS_PER_MS = 1_000_000
PULSE = b'{"tick":true}\n'
type Kind = Literal["scan", "convert"]


def _now() -> int:
    return monotonic_ns() // NANOSECONDS_PER_MS


@dataclass
class Job:
    id: str
    kind: Kind
    queued: int
    started: int = 0
    progress: int = 0
    finished: int = 0
    retries: int = 0
    failures: int = 0
    resumed: bool = False
    deduplicated: bool = False
    status: str = "queued"


def _tick(channel: int) -> None:
    # 检查点可能与定时事件同时到达。单次写入完整短行，避免两行在管道里交错。
    require(os.write(channel, PULSE) == len(PULSE), "任务采样管道中断")


def _pulse(stop: Event, channel: int, office: subprocess.Popen[bytes]) -> None:
    while not stop.wait(PULSE_SECONDS):
        require(office.poll() is None, "Office 进程提前退出")
        _tick(channel)


@contextmanager
def _during_job(office: subprocess.Popen[bytes]) -> Iterator[None]:
    # OCR 原生日志会暂时重定向标准输出，事先复制私有管道。退出任务前停止并收回计时线程。
    stop = Event()
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as channel, ThreadPoolExecutor(1) as pool:
        pulse = pool.submit(_pulse, stop, channel.fileno(), office)
        try:
            yield
        finally:
            stop.set()
        pulse.result()


def _submit(queue: dict[str, Job], kind: Kind) -> None:
    # 同轮同一样本、同一处理类型的重复请求只能复用第一次提交。
    key = digest(kind.encode() + SAMPLE.read_bytes())
    if key in queue:
        queue[key].deduplicated = True
        return
    queue[key] = Job(key, kind, _now())


def _recognize(read: Detector, page: Path) -> str:
    text = read(page)
    require(bool(text.strip()), "未获得有效扫描结果")
    return digest(text.encode())


def _scan(job: Job, read: Detector, pages: tuple[Path, Path], workspace: Path) -> None:
    checkpoint = workspace / "progress.json"
    first = _recognize(read, pages[0])
    job.progress = _now()
    checkpoint.write_text(json.dumps([job.id, first, digest((job.id + first).encode())]))
    _tick(sys.stdout.fileno())
    # 只在首张真实页面写完后中断本次尝试，下一次必须从落盘的检查点恢复。
    raise InterruptedError("独占实验受控中断")


def _scan_with_retry(job: Job, read: Detector, pages: tuple[Path, Path], workspace: Path) -> None:
    try:
        _scan(job, read, pages, workspace)
    except InterruptedError:
        job.failures += 1
        checkpoint = workspace / "progress.json"
        if not checkpoint.is_file():
            raise
        job.retries += 1
        previous = json.loads(checkpoint.read_bytes())
        require(
            len(previous) == 3
            and previous[0] == job.id
            and previous[2] == digest((job.id + previous[1]).encode()),
            "首张扫描检查点不符",
        )
        second = _recognize(read, pages[1])
        require(second != previous[1], "两张不同扫描件的识别结果无法区分")
        job.resumed = True


def _convert(job: Job, profile: str, workspace: Path) -> None:
    source = workspace / "sample.txt"
    source.write_bytes(SAMPLE.read_bytes())
    job.progress = _now()
    _tick(sys.stdout.fileno())
    command = [
        "libreoffice",
        profile,
        "--headless",
        "--convert-to",
        "pdf",
        "--outdir",
        str(workspace),
        str(source),
    ]
    with owned_process(command, pipes=False) as process:
        require(process.wait(timeout=OFFICE_TIMEOUT) == 0, "转换进程异常退出")
    output = source.with_suffix(".pdf")
    require(output.is_file() and output.read_bytes().startswith(b"%PDF-"), "转换未生成 PDF")
    with OPEN_DOCUMENT(str(output)) as document:
        require(document.page_count > 0 and bool(document[0].get_text().strip()), "转换结果无正文")


@contextmanager
def _office(workspace: Path) -> Iterator[tuple[str, subprocess.Popen[bytes]]]:
    profile = "-env:UserInstallation=" + (workspace / "profile").as_uri()
    cmd = [
        "libreoffice",
        profile,
        "--headless",
        "--norestore",
        "--nofirststartwizard",
        "--accept=pipe,name=m0-doc;urp;StarOffice.ServiceManager",
    ]
    with owned_process(cmd, pipes=False) as process:
        yield profile, process


def _execute(
    job: Job,
    read: Detector,
    pages: tuple[Path, Path],
    workspace: Path,
    profile: str,
    office: subprocess.Popen[bytes],
) -> None:
    with _during_job(office):
        job.started = _now()
        if job.kind == "scan":
            _tick(sys.stdout.fileno())
            _scan_with_retry(job, read, pages, workspace)
        else:
            _convert(job, profile, workspace)
        job.finished = _now()
    job.status = "completed"


def _run(report: Approval, workspace: Path) -> None:
    score = report.comparisons[report.selected]
    require(score.fields == len(FIELDS) and score.matched > 0, "所选候选缺有效命中记录")
    engine = verified_engine(score.manifest)
    require(
        (engine.package, engine.version) == (score.package, score.version), "引擎与对照证据不符"
    )
    pages = scans()
    require(digest(pages[0].read_bytes()) == score.scan, "扫描件与候选对照版本不一致")
    read = detector(engine)
    with _office(workspace) as (profile, office):
        require(office.poll() is None, "Office 未常驻")
        barrier("ready", "go", office)
        queue: dict[str, Job] = {}
        _submit(queue, "scan")
        _submit(queue, "convert")
        _submit(queue, "scan")
        for job in queue.values():
            _execute(job, read, pages, workspace, profile, office)
        require(office.poll() is None, "Office 进程已退出")
        emit({"submitted": list(queue), "jobs": [asdict(job) for job in queue.values()]})
        barrier("done", "close", office)


def main() -> int:
    """读取核准报告，真实处理后返回 0，缺少运行条件抛 Missing。"""
    report, _ = read_start()
    with TemporaryDirectory(dir="/tmp") as scratch:
        _run(report, Path(scratch))
    return 0


if __name__ == "__main__":
    sys.exit(guarded(main))
