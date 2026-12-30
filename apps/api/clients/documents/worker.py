# 一次性离线容器从标准输入读取单份原件，只回传转换结果或识别字段。
# 不读取任何主机路径，不写应用日志，异常时关闭输出并返回失败。
import importlib
import json
import os
import signal
import subprocess
import sys
from decimal import Decimal
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

MODELS = Path("/opt/ocr/models")
MAX_BYTES = 52428800 + 1024
PAGE = Path("/tmp/page.png")


@lru_cache(maxsize=1)
def _rapid_engine() -> object:
    engine = importlib.import_module("rapidocr_onnxruntime").RapidOCR(
        det_model_path=str(MODELS / "det.onnx"),
        cls_model_path=str(MODELS / "cls.onnx"),
        rec_model_path=str(MODELS / "rec.onnx"),
        intra_op_num_threads=2,
        inter_op_num_threads=1,
    )
    return engine


type Box = tuple[float, float, float, float]


def _rapid_layout() -> list[tuple[str, str, Box]]:
    engine = _rapid_engine()
    if not callable(engine):
        raise ValueError
    cv = importlib.import_module("cv2")
    np = importlib.import_module("numpy")
    page = cv.imread(str(PAGE))
    results, _ = engine(page)
    lines = []
    for points, text, confidence in results or []:
        x, y, width, height = cv.boundingRect(np.int32(points))
        # 检测器容易漏掉行首独立序号、短横或星号。只对左侧确有墨迹的横排框二次识别。
        pad = round(min(height / 4, page.shape[0] * 0.004))
        start = max(0, x - height * 2)
        row = page[y + pad : y + height - pad, start : x + width + pad]
        margin = row[:, : x - start]
        if margin.size and margin.min() < 128 and width > height * 2:
            extra, _ = engine(row, use_det=False, use_cls=False)
            if extra and _compatible(
                text, extra[0][0], Decimal(str(confidence)), Decimal(str(extra[0][1]))
            ):
                text, confidence = extra[0]
                width += x - start
                x = start
        size_y, size_x = page.shape[:2]
        box = (
            max(x / size_x, 0.0),
            max(y / size_y, 0.0),
            min((x + width) / size_x, 1.0),
            min((y + height) / size_y, 1.0),
        )
        lines.append((str(text), str(confidence), box))
    return lines


def _rapid() -> list[tuple[str, str]]:
    return [(text, score) for text, score, _ in _rapid_layout()]


def _positioned(content: bytes) -> list[tuple[str, str, Box]]:
    signal.alarm(60)
    try:
        PAGE.write_bytes(content)
        try:
            return _rapid_layout()
        except (OSError, RuntimeError):
            return _rapid_layout()
    finally:
        signal.alarm(0)


def _compatible(original: str, candidate: str, score: Decimal, new_score: Decimal) -> bool:
    return bool(
        len(candidate) > len(original)
        and new_score >= score - Decimal("0.1")
        and SequenceMatcher(None, original, candidate).ratio() >= 0.85
    )


def _paddle() -> list[tuple[str, str]]:
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    engine = importlib.import_module("paddleocr").PaddleOCR(
        device="cpu",
        text_detection_model_dir=str(MODELS / "det"),
        text_recognition_model_dir=str(MODELS / "rec"),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        cpu_threads=2,
        enable_mkldnn=False,
    )
    page = list(engine.predict(str(PAGE)))[0]
    return [
        (str(text), str(score))
        for text, score in zip(page["rec_texts"], page["rec_scores"], strict=True)
    ]


def _convert(content: bytes) -> bytes:
    source = Path("/tmp/source.docx")
    source.write_bytes(content)
    subprocess.run(
        [
            "libreoffice",
            "-env:UserInstallation=file:///tmp/office",
            "--headless",
            "--nologo",
            "--norestore",
            "--nofirststartwizard",
            "--convert-to",
            "pdf",
            "--outdir",
            "/tmp",
            str(source),
        ],
        timeout=165,
        check=True,
        stdin=subprocess.DEVNULL,
    )
    return source.with_suffix(".pdf").read_bytes()


def _scan(content: bytes) -> list[tuple[str, str]]:
    signal.alarm(60)
    try:
        PAGE.write_bytes(content)
        detect = _rapid if (MODELS / "det.onnx").is_file() else _paddle
        # 只重试当前页的一次瞬时错误，保留前页结果。两次尝试共用单页超时。
        try:
            return detect()
        except (OSError, RuntimeError):
            return detect()
    finally:
        signal.alarm(0)


def _process(content: bytes) -> bytes:
    if not content or len(content) > MAX_BYTES:
        raise ValueError
    sys.path[:0] = ["/opt", "/opt/ocr/site"]
    if sys.argv[1] == "recognize":
        rows = _scan(content)
        peak = int(Path("/sys/fs/cgroup/memory.peak").read_text())
        return json.dumps([rows, peak], ensure_ascii=False).encode()
    header, _, data = content.partition(b"\n")
    fmt, page, alias = json.loads(header)
    if sys.argv[1] == "tender":
        sys.path.insert(1, "/opt/tender")
        layout = importlib.import_module("tender_layout")
        return bytes(layout.locate(data, fmt, _convert, _positioned))
    if fmt == "docx":
        data = _convert(data)
        fmt = "pdf"
    render = importlib.import_module("render")
    return bytes(render.extract(data, fmt, page, alias, _scan))


def main() -> int:
    """从容器私有管道处理单页图像或 DOCX，成功返回零，失败只返回状态码。"""
    output = os.dup(1)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    try:
        result = _process(sys.stdin.buffer.read(MAX_BYTES + 1))
        with os.fdopen(output, "wb") as stream:
            stream.write(result)
    except Exception:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
