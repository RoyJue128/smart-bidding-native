# 无网容器内按可见页坐标拆分 PDF，表格优先保留行列，纯图页单页 OCR。
# 保留定位事实，不识别标包政策、判断废标或调用外部服务。
import json
from collections.abc import Callable
from importlib import import_module
from io import BytesIO
from typing import Protocol, TypedDict

import pymupdf

_OPEN: Callable[..., pymupdf.Document] = pymupdf.open
_RECT: Callable[..., pymupdf.Rect] = pymupdf.Rect
MAX_TEXT = 2_000_000
MAX_PAGES = 2000
MAX_ROWS = 30000
MAX_RESPONSE = 32 * 1024 * 1024
type Box = tuple[float, float, float, float]
type Row = tuple[str, int | None, Box | None, str | None, bool, str, bool]
type Scan = Callable[[bytes], list[tuple[str, str, Box]]]


def _relative(rect: pymupdf.Rect, page: pymupdf.Page) -> Box | None:
    bounds = page.rect
    visible = rect & bounds
    if visible.is_empty or visible.width <= 0 or visible.height <= 0:
        return None
    return (
        visible.x0 / bounds.width,
        visible.y0 / bounds.height,
        visible.x1 / bounds.width,
        visible.y1 / bounds.height,
    )


class _Cells(Protocol):
    bbox: Box


class _Grid(Protocol):
    rows: list[_Cells]

    def extract(self) -> list[list[str | None]]: ...


class _Page(Protocol):
    def find_tables(self) -> list[_Grid]: ...
    def close(self) -> None: ...


class _PDF(Protocol):
    pages: list[_Page]


class _Span(TypedDict):
    text: str


class _Line(TypedDict):
    bbox: Box
    spans: list[_Span]


def _tables(source: _PDF, page: pymupdf.Page) -> list[Row]:
    if not page.get_drawings():
        return []
    pdf_page = source.pages[page.number]
    result: list[Row] = []
    for table in pdf_page.find_tables():
        for cells, row in zip(table.extract(), table.rows, strict=True):
            text = "\t".join(cell or "" for cell in cells)
            box = _relative(_RECT(row.bbox), page)
            if text.strip() and box:
                result.append((text, page.number + 1, box, "1", True, "", False))
    pdf_page.close()
    return result


def _inside(box: Box | None, tables: list[Row]) -> bool:
    if box is None:
        return False
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(t[2] and t[2][0] <= x <= t[2][2] and t[2][1] <= y <= t[2][3] for t in tables)


def _lines(page: pymupdf.Page, tables: list[Row]) -> list[Row]:
    extract: Callable[..., dict[str, list[dict[str, list[_Line]]]]] = page.get_text
    rows: list[Row] = []
    for block in extract("dict", flags=0, sort=True)["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"])
            box = _relative(_RECT(line["bbox"]) * page.rotation_matrix, page)
            if text.strip() and not _inside(box, tables):
                rows.append((text, page.number + 1, box, "1", False, "", box is None))
    return rows


def _scan_page(page: pymupdf.Page, scan: Scan) -> list[Row]:
    raster = import_module("render")._raster(page)
    return [
        (text, page.number + 1, box, score, False, f"ocr:{index}", False)
        for index, (text, score, box) in enumerate(scan(raster), 1)
        if text.strip()
    ]


def _read(content: bytes, fmt: str, scan: Scan) -> tuple[int, list[Row]]:
    rows: list[Row] = []
    size = 0
    tables_file = import_module("pdfplumber").open(BytesIO(content))
    with tables_file as source, _OPEN(stream=content, filetype="pdf") as pdf:
        if pdf.needs_pass or not 1 <= pdf.page_count <= MAX_PAGES:
            raise ValueError
        for page in pdf:
            tables = _tables(source, page) if fmt == "pdf" else []
            lines = tables + _lines(page, tables)
            if not lines:
                lines = _scan_page(page, scan)
            lines.sort(key=lambda r: (r[2][1], r[2][0]) if r[2] else (1, 1))
            size += sum(len(line[0]) for line in lines)
            rows.extend(lines)
            if size > MAX_TEXT or len(rows) > MAX_ROWS:
                raise ValueError
        return pdf.page_count, rows


def locate(content: bytes, fmt: str, convert: Callable[[bytes], bytes], scan: Scan) -> bytes:
    """按 MIME 对应格式解析内存原件，返回页数和行的 JSON。加密、损坏或超限拒绝。"""
    if fmt == "docx":
        word = import_module("word_nodes")
        nodes = word.paragraphs(content)
        pages, rows = _read(convert(content), fmt, scan)
        rows = word.align(nodes, rows)
    elif fmt == "pdf":
        pages, rows = _read(content, fmt, scan)
    else:
        raise ValueError
    raw = json.dumps([pages, rows], ensure_ascii=False).encode()
    if len(raw) > MAX_RESPONSE:
        raise ValueError
    return raw
