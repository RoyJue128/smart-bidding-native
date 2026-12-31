"""核对转换出的真实 PDF 页面、内嵌字库和扫描图。仅以正文、表格中文取证。
不从所选字体、系统映射或子集自述名推断字形的地区标准和原厂合规。
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict

import pymupdf

from apps.api.domain.layouts import Layout
from tests.m3.materials import OPEN
from tests.m5.materials import UPPER
from tests.m6.baseline import STAMP, Baseline
from tests.m6.paper import Pixels, fingerprint, verify_docx

BODY_SIZE = 12
HEADER_END = 28
FOOTER_START = 780
A4 = (595, 842)
CJK = re.compile("[\u3400-\u9fff]")
PIXMAP: Callable[[pymupdf.Document, int], pymupdf.Pixmap] = pymupdf.Pixmap


class Span(TypedDict):
    bbox: tuple[float, float, float, float]
    chars: tuple[tuple[int, int, tuple[float, float], tuple[float, float, float, float]], ...]
    type: int
    size: float
    opacity: float
    font: str


FONTS: Callable[[pymupdf.Page], list[tuple[int, str, str, str, str, str]]] = pymupdf.Page.get_fonts
TRACE: Callable[[pymupdf.Page], list[Span]] = pymupdf.Page.get_texttrace
TEXT: Callable[[pymupdf.Page], str] = pymupdf.Page.get_text


@dataclass(frozen=True)
class Evidence:
    font: str
    pages: int
    attachments: int
    characters: int


def _name(name: str) -> str:
    return re.sub(r"^[A-Z]{6}\+", "", name)


def _embedded(page: pymupdf.Page, trace: str) -> str:
    entries = {
        (_name(entry[3]), entry[0])
        for entry in FONTS(page)
        if _name(entry[3]).startswith(_name(trace))
    }
    # 同一全名可拆成数个字形子集，每个嵌入流均需有实际字库。
    [name] = {full for full, _ in entries}
    assert page.parent and trace
    for _, xref in entries:
        assert xref > 0
        raw = page.parent.extract_font(xref)
        assert raw[3] and raw[1] not in {"", "n/a"}
    return name


def _body(page: pymupdf.Page, fonts: set[str]) -> str:
    text: list[str] = []
    for span in TRACE(page):
        left, top, right, bottom = span["bbox"]
        if bottom < HEADER_END or top > FOOTER_START or abs(span["size"] - BODY_SIZE) > 0.1:
            continue
        chars = span["chars"]
        assert span["type"] == 0 and span["opacity"] > 0 and right > left
        assert left >= 0 and right <= page.rect.width
        line = "".join(chr(char[0]) for char in chars)
        assert "\ufffd" not in line
        if CJK.search(line):
            assert all(char[1] > 0 for char in chars if CJK.fullmatch(chr(char[0])))
            fonts.add(_embedded(page, span["font"]))
        text.append(line)
    return "".join(text)


def _picture(page: pymupdf.Page) -> Pixels:
    [image] = page.get_image_info(xrefs=True)
    assert image["xref"] > 0 and page.parent
    left, top, right, bottom = image["bbox"]
    assert 0 <= left < right <= page.rect.width and 0 <= top < bottom <= page.rect.height
    pixmap = PIXMAP(page.parent, image["xref"])
    return fingerprint(pixmap.width, pixmap.height, bytes(pixmap.samples))


def _marks(page: pymupdf.Page, number: int) -> None:
    spans = TRACE(page)
    top = [s for s in spans if s["bbox"][3] < HEADER_END]
    bottom = [s for s in spans if s["bbox"][1] > FOOTER_START]
    assert all(s["opacity"] > 0 and s["type"] == 0 for s in top + bottom)
    assert "".join(chr(c[0]) for s in top for c in s["chars"]) == STAMP
    assert "".join(chr(c[0]) for s in bottom for c in s["chars"]) == str(number)
    assert STAMP in TEXT(page).replace(" ", "").replace("\n", "")


def _pages(
    doc: pymupdf.Document, state: Layout, images: list[Pixels], before: Baseline
) -> Evidence:
    texts: list[str] = []
    fonts: set[str] = set()
    observed: list[Pixels] = []
    assert len(doc) == len(state.pages)
    for number, info in enumerate(state.pages, 1):
        page = doc[number - 1]
        assert info.number == number
        assert (round(page.rect.width), round(page.rect.height)) == A4
        _marks(page, number)
        if info.area == "attachment":
            observed.append(_picture(page))
        elif info.area == "body":
            texts.append(_body(page, fonts))
            assert not page.get_image_info()
        else:
            assert info.area == "cover" and not texts
    assert observed == images and images
    body = "".join(texts)
    for token in ("巡检设备核对首段", "原件核对次段", "计价范围", "462.00", UPPER):
        assert token in body
    expected = "".join(part.text for part in before.segments if part.kind != "heading")
    assert re.sub(r"\s+", "", body) == re.sub(r"\s+", "", expected)
    [actual] = fonts
    return Evidence(actual, len(doc), len(images), len(CJK.findall(body)))


def verify_pdf(before: Baseline, state: Layout, docx: bytes, pdf: bytes) -> Evidence:
    """交叉验证书签、目录缓存、实际页、正文与表格字体及逐页水印。缺证立即失败。"""
    headings = [part for part in before.segments if part.kind == "heading"]
    with OPEN(stream=pdf, filetype="pdf") as doc:
        entries = doc.get_toc()
        numbers: list[int] = []
        for item, part in zip(entries, headings, strict=True):
            _, title, page = item
            assert title == part.text and 1 <= page <= len(doc)
            assert state.pages[page - 1].area == "body"
            actual = "".join(
                chr(char[0])
                for span in TRACE(doc[page - 1])
                if abs(span["size"] - 16) < 0.1
                for char in span["chars"]
            )
            assert title in actual
            numbers.append(page)
        assert numbers == sorted(numbers)
        assert state.pages[numbers[0] - 1].number == numbers[0]
        images = verify_docx(before, docx, numbers, state.config)
        observed = _pages(doc, state, images, before)
    assert state.proof and state.proof.actual_font == observed.font
    return observed
