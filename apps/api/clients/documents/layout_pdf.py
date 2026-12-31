# 从实际 PDF 的书签、文字绘制指令、字体流和图像核对成品，不依据请求推断字体。
# 只有 PDF 辅助比对去除排版空白，逐字与空格核对由 DOCX 原始流独立完成。
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from typing import TypedDict

import pymupdf

from apps.api.clients.documents.layout_office import LIMIT
from apps.api.clients.documents.layout_read import Reading
from apps.api.clients.documents.layout_word import FONTS, SEAL
from apps.api.domain.layouts import WATERMARK, Extraction, Page

_OPEN: Callable[..., pymupdf.Document] = pymupdf.open
_PIXMAP: Callable[..., pymupdf.Pixmap] = pymupdf.Pixmap
_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
_AMOUNT = re.compile(r"[0-9]+(?:\.[0-9]+)?")


class Span(TypedDict):
    font: str
    size: float
    bbox: tuple[float, float, float, float]
    chars: tuple[tuple[int, int, tuple[float, float], tuple[float, float, float, float]], ...]
    type: int
    opacity: float


@dataclass
class Scan:
    pages: list[Page] = field(default_factory=list)
    front: list[str] = field(default_factory=list)
    body: list[str] = field(default_factory=list)
    fonts: set[str] = field(default_factory=set)
    images: list[int] = field(default_factory=list)
    pixels: dict[tuple[str, bytes], list[int]] = field(default_factory=dict)
    section: str = ""
    failures: set[str] = field(default_factory=set)
    embedded: dict[int, bool] = field(default_factory=dict)


def _compact(text: str) -> str:
    return "".join(text.split())


def _topics(doc: pymupdf.Document) -> list[tuple[str, int]]:
    return [(title, page) for level, title, page in doc.get_toc() if level == 1]


def heading_pages(pdf: bytes) -> tuple[int, ...]:
    """从首轮转换件返回实际章首页，空目录或定位失败拒绝。"""
    with _OPEN(stream=pdf, filetype="pdf") as doc:
        pages = tuple(n for _, n in _topics(doc))
        if not pages or min(pages) < 3 or max(pages) > 2000:
            raise ValueError
        return pages


def _face(page: pymupdf.Page, span: Span, scan: Scan) -> str:
    # MuPDF 字形记录的字体名可能被截短。仅以本页真实内嵌字体流解析唯一全名。
    get_fonts: Callable[[], list[tuple[int, str, str, str, str, str]]] = page.get_fonts
    fonts: dict[int, str] = {x[0]: x[3].split("+")[-1] for x in get_fonts()}
    matches = {name for name in fonts.values() if name.startswith(span["font"])}
    if len(matches) != 1:
        return ""
    name = next(iter(matches))
    for ref in (key for key, value in fonts.items() if value == name):
        if ref not in scan.embedded:
            scan.embedded[ref] = bool(page.parent.extract_font(ref)[3])
        if not scan.embedded[ref]:
            return ""
    return name


def _text(span: Span) -> str:
    return "".join(chr(c[0]) for c in span["chars"])


def _chars(page: pymupdf.Page, span: Span, scan: Scan) -> None:
    text = _text(span)
    if span["type"] != 0 or span["opacity"] <= 0 or "\ufffd" in text:
        scan.failures.add("glyphs")
    if not _CJK.search(text):
        return
    name = _face(page, span, scan)
    if not name or any(c[1] <= 0 for c in span["chars"] if _CJK.match(chr(c[0]))):
        scan.failures.add("glyphs")
    if abs(span["size"] - 12) < 0.1:
        scan.fonts.add(name)


def _traces(page: pymupdf.Page, scan: Scan, final: bool) -> list[Span]:
    get_traces: Callable[[], list[Span]] = page.get_texttrace
    traces = get_traces()
    header = "".join(_text(s) for s in traces if s["bbox"][3] < 28)
    footer = "".join(_text(s) for s in traces if s["bbox"][1] > 780)
    if final and WATERMARK in _compact("".join(_text(s) for s in traces)):
        raise ValueError
    if header != ("" if final else WATERMARK):
        scan.failures.add("watermark")
    if footer != str(page.number + 1):
        scan.failures.add("pagination")
    if abs(page.rect.width - 595.28) > 1 or abs(page.rect.height - 841.89) > 1:
        scan.failures.add("a4")
    return [s for s in traces if s["bbox"][3] >= 28 and s["bbox"][1] <= 780]


def _digest(image: pymupdf.Pixmap) -> bytes:
    if image.n != 3:
        raise ValueError
    state = sha256(f"{image.width}/{image.height}/".encode())
    state.update(image.samples)
    return state.digest()


def _image(page: pymupdf.Page, reading: Reading, scan: Scan, ref: int) -> Page:
    # 缺图时不能把下一张图顺移到缺失的资料号。仅登记同章、像素一致且未消费的引用。
    digest = _digest(_PIXMAP(page.parent, ref))
    candidates = scan.pixels.get((scan.section, digest))
    if not candidates:
        scan.failures.add("attachments")
        return Page(page.number + 1, "attachment", scan.section)
    index = candidates.pop(0)
    scan.images.append(index)
    return Page(page.number + 1, "attachment", scan.section, reading.images[index][0])


def _visible_front(spans: list[Span]) -> None:
    for span in spans:
        if span["type"] != 0 or span["opacity"] <= 0 or "\ufffd" in _text(span):
            raise ValueError
        if any(c[1] <= 0 and not chr(c[0]).isspace() for c in span["chars"]):
            raise ValueError


def _page(page: pymupdf.Page, reading: Reading, scan: Scan) -> Page:
    spans = _traces(page, scan, reading.final)
    text = "".join(_text(s) for s in spans)
    images = page.get_image_info(xrefs=True)
    if images:
        if text.strip() or len(images) != 1 or not images[0]["xref"]:
            scan.failures.add("attachments")
            return Page(page.number + 1, "attachment", scan.section)
        return _image(page, reading, scan, images[0]["xref"])
    if not scan.section:
        if reading.final:
            _visible_front(spans)
        scan.front.append(text)
        return Page(page.number + 1, "cover")
    for span in spans:
        _chars(page, span, scan)
    scan.body.append(text)
    return Page(page.number + 1, "body", scan.section)


def _page_ends(pages: list[str]) -> set[int]:
    ends = set()
    total = 0
    for text in pages:
        total += len(_compact(text))
        ends.add(total)
    return ends


def _front(scan: Scan, reading: Reading, topics: list[tuple[str, int]]) -> None:
    front = _compact("".join(scan.front))
    if reading.final and (
        not scan.front
        or not reading.notice
        and not _compact(scan.front[0]).startswith(_compact(reading.cover[0]))
    ):
        raise ValueError
    if reading.notice:
        # 提示可自然续页，但必须从首页开始，末行后另起封面，不得吞并正文。
        prefix = _compact("".join(reading.notice))
        if not scan.front or not _compact(scan.front[0]).startswith(_compact(reading.notice[0])):
            raise ValueError
        if not front.startswith(prefix) or len(prefix) not in _page_ends(scan.front):
            raise ValueError
        front = front[len(prefix) :]
    cover = _compact("".join(reading.cover) + (SEAL if reading.seal else ""))
    if not front.startswith(cover) or (SEAL in front) != reading.seal:
        scan.failures.add("seal")
    toc = ["目录", *(title + "\t" + str(n) for title, n in topics)]
    if reading.toc != toc:
        scan.failures.add("toc")
    rendered = front[len(cover) :]
    expected = "目录" + "".join(_compact(title) + str(n) for title, n in topics)
    if re.sub(r"\.{2,}", "", rendered) != expected:
        scan.failures.add("toc")


def _verify(scan: Scan, reading: Reading) -> Extraction:
    source = _compact("".join(seg.text for seg in reading.segments))
    actual = _compact("".join(scan.body))
    if not actual or source != actual:
        scan.failures.update(("pdfText", "templates"))
    if _AMOUNT.findall(source) != _AMOUNT.findall(actual):
        scan.failures.add("amounts")
    if not reading.intact or scan.images != list(range(len(reading.images))):
        scan.failures.add("attachments")
    name = next(iter(scan.fonts)) if len(scan.fonts) == 1 else ""
    if not name:
        scan.failures.add("glyphs")
    if not reading.config or not name.startswith(
        FONTS[reading.config.font_label].replace(" ", "")[:-2]
    ):
        scan.failures.add("styles")
    checks = (
        "a4",
        "styles",
        "seal",
        "toc",
        "templates",
        "pagination",
        "attachments",
        "watermark",
        "glyphs",
        "amounts",
        "pdfText",
    )
    return Extraction(
        tuple(reading.segments),
        tuple(scan.pages),
        tuple(c for c in checks if c not in scan.failures),
        name,
        reading.config,
    )


def verify_pdf(reading: Reading, pdf: bytes) -> Extraction:
    """输入成品回读和 PDF 字节，输出逐页观测及核实项，无法分页定位时拒绝。"""
    if not pdf.startswith(b"%PDF-") or len(pdf) > LIMIT:
        raise ValueError
    scan = Scan()
    for index, (item, png) in enumerate(reading.images):
        scan.pixels.setdefault((item.section, _digest(_PIXMAP(png))), []).append(index)
    with _OPEN(stream=pdf, filetype="pdf") as doc:
        headings = [s for s in reading.segments if s.kind == "heading"]
        topics = _topics(doc)
        if not 3 <= len(doc) <= 2000 or not headings:
            raise ValueError
        starts = {n: s for s, (_, n) in zip(headings, topics, strict=True)}
        if len(starts) != len(headings) or list(starts) != sorted(starts):
            raise ValueError
        for page in doc:
            if page.number + 1 in starts:
                scan.section = starts[page.number + 1].section
            scan.pages.append(_page(page, reading, scan))
        if [t for t, _ in topics] != [s.text for s in headings]:
            scan.failures.add("templates")
        _front(scan, reading, topics)
    return _verify(scan, reading)
