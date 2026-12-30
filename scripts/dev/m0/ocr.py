# 同一脱敏扫描件的两候选对照与离线运行包检查，仅用于独占 P3。
# 绝不自行选择引擎或下载模型。对照只发布摘要、命中计数、耗时和峰值。
import hashlib
import importlib
import json
import os
import platform
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib.metadata import distributions
from pathlib import Path
from time import monotonic_ns
from typing import Literal

from pydantic import Field

from apps.api.clients.documents.preview import LocalPreview
from scripts.dev.m0.runtime import (
    HASH,
    SAMPLE,
    SAMPLE_HASH,
    Missing,
    Record,
    Score,
    digest,
    emit,
    exclusive,
    guarded,
    require,
    tree_hash,
)

ROOT = Path("/opt/ocr")
MODELS = ROOT / "models"
SITE = ROOT / "site"
FIELDS = (3, 4, 5, 6, 7)
NANOSECONDS_PER_MS = 1_000_000
type Detector = Callable[[Path], str]


class Engine(Record):
    package: Literal["rapidocr-onnxruntime", "paddleocr"]
    version: str = Field(min_length=1)
    platform: Literal["linux/arm64"]
    python: str
    wheel: str
    release_sha256: str
    wheel_sha256: str
    lock_sha256: str
    site_sha256: str
    packages: dict[str, str]
    models: dict[str, str]


def _canonical(name: str) -> str:
    return re.sub("[-_.]+", "-", name).lower()


def _check_lock(engine: Engine) -> None:
    # 单个平台每行锁定一个发行文件，所有传递依赖都须与离线安装目录一致。
    lock = ROOT / "requirements.lock"
    require(lock.is_file() and not lock.is_symlink(), "缺离线运行依赖锁")
    raw = lock.read_bytes()
    require(digest(raw) == engine.lock_sha256, "运行依赖锁摘要不符")
    packages = {}
    for line in raw.decode().splitlines():
        match = re.fullmatch(r"([\w.-]+)==([\w.+!\-]+) --hash=sha256:([a-f0-9]{64})", line)
        if match is None:
            raise Missing("离线锁需要逐包精确版本与 SHA-256")
        name, version, checksum = match.groups()
        key = _canonical(name)
        require(key not in packages, "离线锁中有重复包")
        packages[key] = version
        if key == engine.package:
            require(checksum == engine.wheel_sha256, "官方包与依赖锁不匹配")
    require(engine.package in packages and packages == engine.packages, "缺少已核准依赖")


def _check_release(engine: Engine) -> None:
    # 官方元数据、离线安装目录、完整依赖锁和模型清单均须由同一个已核准的摘要绑定。
    metadata = ROOT / "pypi.json"
    require(metadata.is_file() and not metadata.is_symlink(), "缺官方发行元数据")
    raw = metadata.read_bytes()
    require(digest(raw) == engine.release_sha256, "官方发行元数据摘要不符")
    release = json.loads(raw)
    require(
        _canonical(release["info"]["name"]) == engine.package
        and release["info"]["version"] == engine.version,
        "官方版本不匹配",
    )
    files = [item for item in release["urls"] if item["filename"] == engine.wheel]
    require(
        len(files) == 1
        and engine.wheel.endswith(".whl")
        and bool(HASH.fullmatch(engine.wheel_sha256))
        and files[0]["packagetype"] == "bdist_wheel"
        and files[0]["yanked"] is False
        and files[0]["url"].startswith("https://files.pythonhosted.org/")
        and files[0]["digests"]["sha256"] == engine.wheel_sha256,
        "官方发行文件校验不符",
    )
    _check_lock(engine)
    require(SITE.is_dir() and not SITE.is_symlink(), "缺离线安装目录")
    installed = {
        _canonical(str(p.metadata["Name"])): p.version for p in distributions(path=[str(SITE)])
    }
    require(
        installed == engine.packages and installed.get(engine.package) == engine.version,
        "离线运行时与已核准依赖版本不符",
    )
    require(tree_hash(SITE) == engine.site_sha256, "离线依赖内容变更")


def _check_models(engine: Engine) -> None:
    require(MODELS.is_dir() and not MODELS.is_symlink(), "缺本机模型目录")
    files = {}
    for item in MODELS.rglob("*"):
        require(not item.is_symlink(), "模型文件不能是符号链接")
        if item.is_file():
            with item.open("rb") as stream:
                files[item.relative_to(MODELS).as_posix()] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    require(bool(files) and files == engine.models, "缺模型文件或逐文件校验失败")


def verified_engine(fingerprint: str) -> Engine:
    """以核准摘要检查引擎及模型，返回实际安装信息，缺失或不符抛 Missing。"""
    exclusive()
    manifest = ROOT / "manifest.json"
    require(manifest.is_file() and not manifest.is_symlink(), "缺 OCR 引擎与模型清单")
    raw = manifest.read_bytes()
    require(digest(raw) == fingerprint, "缺少已核准 OCR 版本和模型摘要")
    engine = Engine.model_validate_json(raw)
    require(
        sys.platform == "linux"
        and platform.machine() == "aarch64"
        and platform.python_version() == engine.python,
        "OCR 平台或 Python 版本不符",
    )
    _check_release(engine)
    _check_models(engine)
    return engine


def _rapid() -> Detector:
    module = importlib.import_module("rapidocr_onnxruntime")
    run = module.RapidOCR(
        det_model_path=str(MODELS / "det.onnx"),
        rec_model_path=str(MODELS / "rec.onnx"),
        cls_model_path=str(MODELS / "cls.onnx"),
    )

    def detect(path: Path) -> str:
        rows, _ = run(str(path))
        require(isinstance(rows, list) and bool(rows), "未识别到扫描内容")
        return "".join(row[1] for row in rows)

    return detect


def _paddle() -> Detector:
    module = importlib.import_module("paddleocr")
    run = module.PaddleOCR(
        device="cpu",
        text_detection_model_dir=str(MODELS / "det"),
        text_recognition_model_dir=str(MODELS / "rec"),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )

    def detect(path: Path) -> str:
        rows = list(run.predict(str(path)))
        require(len(rows) == 1, "扫描页数不符")
        return "".join(rows[0]["rec_texts"])

    return detect


@contextmanager
def _quiet() -> Iterator[None]:
    # 独占进程单并发执行，避免第三方原生日志和识别内容进入事件管道。
    with open(os.devnull, "w") as sink:
        saved = (os.dup(1), os.dup(2))
        try:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
            yield
        finally:
            for fd, original in enumerate(saved, 1):
                os.dup2(original, fd)
                os.close(original)


def detector(engine: Engine) -> Detector:
    """仅装配通过离线检查的本机候选，返回页面识别函数，缺适配或缺依赖时拒绝。"""
    sys.path.insert(0, str(SITE))
    with _quiet():
        if engine.package == "rapidocr-onnxruntime":
            require(
                {"det.onnx", "cls.onnx", "rec.onnx"} <= engine.models.keys(), "缺本地 ONNX 模型"
            )
            run = _rapid()
        else:
            require(engine.version.startswith("3."), "本地候选尚缺匹配适配")
            require(
                {"det", "rec"} <= {p.split("/")[0] for p in engine.models}, "缺本地检测或识别模型"
            )
            run = _paddle()

    def recognize(path: Path) -> str:
        with _quiet():
            return run(path)

    return recognize


def scans() -> tuple[Path, Path]:
    """从固定脱敏夹具创建两张临时扫描件，返回路径，样本或锚点不符抛 Missing。"""
    source = LocalPreview.from_sample(
        org_id="org-01", project_id="project-01", revision=1, stage=1, confirmed_through=0
    )
    paths = (Path("/tmp/first.png"), Path("/tmp/second.png"))
    for name, path in zip(("anchor-01", "anchor-02"), paths, strict=True):
        anchor = source.lookup("org-01", "project-01", name)
        if anchor is None:
            raise RuntimeError
        with path.open("xb") as out:
            out.write(source.render(anchor, "P3-LAB"))
    return paths


def _normalized(text: str) -> str:
    return re.sub(r"[\s*#]", "", text).casefold()


def compare() -> int:
    """取同一脱敏样本和外部核准的候选摘要，记录首张扫描五个字段命中数，无有效记录抛 Missing。"""
    proof = os.getenv("M0_REPORT_SHA256", "")
    engine = verified_engine(proof)
    data = sys.stdin.buffer.read(8192)
    require(digest(data) == SAMPLE_HASH, "对照输入与批准样本不符")
    with SAMPLE.open("xb") as file:
        file.write(data)
    lines = data.decode().splitlines()
    page = scans()[0]
    start = monotonic_ns()
    text = _normalized(detector(engine)(page))
    elapsed = (monotonic_ns() - start + NANOSECONDS_PER_MS - 1) // NANOSECONDS_PER_MS
    require(bool(text), "OCR 未返回可用文字")
    hits = sum(_normalized(lines[index - 1]) in text for index in FIELDS)
    peak = int(Path("/sys/fs/cgroup/memory.peak").read_text())
    score = Score(
        package=engine.package,
        version=engine.version,
        platform=engine.platform,
        manifest=proof,
        scan=digest(page.read_bytes()),
        fields=len(FIELDS),
        matched=hits,
        elapsed_ms=elapsed,
        peak_bytes=peak,
    )
    emit(score.model_dump())
    return 0


if __name__ == "__main__":
    sys.exit(guarded(compare))
