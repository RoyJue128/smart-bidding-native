# 封装本机离线单页 OCR 及 Office 转换。容器只接收原件字节和必要的水印信息。
# 无可用引擎时上报服务异常，不补造识别结果。
import os
import subprocess
from decimal import Decimal
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, TypeAdapter, ValidationError

from apps.api.domain.errors import BusinessError, Code

TENDER = "bid-m3-tenders:1"
RAPID = "bid-m2-documents-rapid:1"
PADDLE = "bid-m2-documents-paddle:1"
OCR_SECONDS = 60
OFFICE_SECONDS = 180
MAX_PAGE_BYTES = 52428800 + 1024
MAX_ROWS_BYTES = 2 * 1024 * 1024
_SERIAL = Lock()
_RUNTIME = ["docker", "--context=default"]
_ENV = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]}
type Text = Annotated[str, Field(min_length=1, max_length=4096)]
type Score = Annotated[Decimal, Field(ge=0, le=1, allow_inf_nan=False)]
type Lines = tuple[tuple[str, Decimal], ...]
_ROWS = TypeAdapter(tuple[tuple[tuple[Text, Score], ...], Annotated[int, Field(gt=0)]])


def _local_runtime() -> None:
    endpoint = subprocess.run(
        [*_RUNTIME, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        capture_output=True,
        env=_ENV,
        timeout=5,
        check=True,
    ).stdout
    if not endpoint.startswith(b"unix://"):
        raise BusinessError(Code.OFFLINE)


def _command(name: str, image: str, mode: str) -> list[str]:
    return [
        *_RUNTIME,
        "run",
        "--rm",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user=65532:65532",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=512m,mode=1777",
        "--pids-limit=128",
        "--memory=4g",
        "--memory-swap=4g",
        "--cpus=2",
        "--log-driver=none",
        "-i",
        "--entrypoint=/work/apps/api/.venv/bin/python",
        image,
        "-I",
        "-B",
        "/opt/worker.py",
        mode,
    ]


def _call(
    content: bytes, mode: Literal["recognize", "parse", "preview", "tender"], image: str
) -> bytes:
    if (mode == "tender" and image != TENDER) or (
        mode != "tender" and image not in {RAPID, PADDLE}
    ):
        raise BusinessError(Code.OFFLINE)
    name = "bid-page-" + uuid4().hex
    command = _command(name, image, mode)
    timeout = {"recognize": OCR_SECONDS, "preview": OFFICE_SECONDS, "parse": 3600, "tender": 3600}[
        mode
    ]
    try:
        result = subprocess.run(
            command, input=content, capture_output=True, env=_ENV, timeout=timeout, check=True
        )
    except subprocess.TimeoutExpired:
        subprocess.run(
            [*_RUNTIME, "rm", "--force", "--volumes", name],
            capture_output=True,
            env=_ENV,
            timeout=10,
            check=False,
        )
        raise BusinessError(Code.OFFLINE) from None
    return result.stdout


def process(
    content: bytes, mode: Literal["recognize", "parse", "preview", "tender"], image: str
) -> bytes:
    """按固定模式隔离处理已验输入，返回管道字节，超时或运行错误抛 OFFLINE。"""
    if not content or len(content) > MAX_PAGE_BYTES:
        raise BusinessError(Code.BAD)
    try:
        with _SERIAL:
            _local_runtime()
            return _call(content, mode, image)
    except (OSError, subprocess.SubprocessError):
        raise BusinessError(Code.OFFLINE) from None


def recognize(image_bytes: bytes, image: str = RAPID) -> Lines:
    """输入单页扫描件，返回真实 OCR 行记录。无有效服务时抛 OFFLINE。"""
    return measure_scan(image_bytes, image)[0]


def measure_scan(image_bytes: bytes, image: str) -> tuple[Lines, int]:
    """输入已规范化的单页 PNG，返回识别行与容器峰值字节数。无效图片或引擎错误拒绝。"""
    if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BusinessError(Code.BAD)
    raw = process(image_bytes, "recognize", image)
    if len(raw) > MAX_ROWS_BYTES:
        raise BusinessError(Code.OFFLINE)
    try:
        return _ROWS.validate_json(raw)
    except ValidationError:
        raise BusinessError(Code.OFFLINE) from None
