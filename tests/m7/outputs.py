"""独立解包正式 DOCX 和 PDF，以人工冻结的内容、证据和决定作预期。
目录页码与实际书签交叉检查，分别检查独立首页、普通页眉和全部打印页。
"""

from io import BytesIO
from zipfile import ZipFile

import pymupdf

from apps.api.domain.layouts import Extraction, LayoutConfig
from apps.api.domain.review import RISK_TITLE, Notice
from tests.m3.materials import OPEN
from tests.m5.materials import UPPER
from tests.m6.baseline import STAMP, Baseline
from tests.m6.damage import WORD, document, xml
from tests.m6.paper import BID, Pixels, _order, _style, _verify_content
from tests.m6.pdf import A4, FOOTER_START, HEADER_END, TEXT, TRACE, _body, _picture
from tests.m7.probe import Pair
from tests.m7.wire import Page

REQUIRED = {
    "a4",
    "styles",
    "seal",
    "toc",
    "templates",
    "pagination",
    "attachments",
    "glyphs",
    "amounts",
    "pdfText",
    "noDraft",
    "riskPage",
}


def notices(page: Page) -> tuple[Notice, ...]:
    """只取当前扫描实际生效的决定，按决定号与成品风险行逐项比较。"""
    rows = [
        (i.waiver.id, Notice(i.id, i.title, i.waiver.reason, i.waiver.alias, i.waiver.at))
        for i in page.issues
        if i.waiver
    ]
    return tuple(v for _, v in sorted(rows))


def _compact(text: str) -> str:
    return "".join(text.split())


def _risk(lines: list[str], expected: tuple[Notice, ...]) -> None:
    if not expected:
        assert not lines
        return
    assert lines[0] == RISK_TITLE
    for line, item in zip(lines[1:], expected, strict=True):
        values = (item.issue, item.title, item.reason, item.alias, item.at)
        index = 0
        for value in values:
            index = line.index(value, index) + len(value)


def _headers(source: ZipFile) -> None:
    for name in source.namelist():
        if not name.startswith("word/") or not name.endswith(".xml"):
            continue
        content = "".join(xml(source.read(name)).itertext())
        assert STAMP not in _compact(content)
        if name.startswith("word/header"):
            assert not content.strip()


def _word(
    base: Baseline, item: Pair, pages: list[int], config: LayoutConfig
) -> tuple[list[Pixels], list[str]]:
    body = document(item.files.docx)
    nodes = list(body.iter(WORD + "p"))
    _style(body, nodes, config)
    roles = [p.attrib[BID + "role"] for p in nodes]
    first = roles.index("heading")
    prefix = roles[:first]
    lines = ["".join(n.text or "" for n in p.iter(WORD + "t")) for p in nodes[:first]]
    risks = lines[: prefix.count("risk")]
    _risk(risks, item.notices)
    toc = prefix.count("toc")
    assert (
        prefix
        == ["risk"] * len(risks)
        + ["cover"] * 4
        + ["seal"] * int(config.show_seal_box)
        + ["toc"] * toc
    )
    codes = " ".join(n.text or "" for p in nodes[:first] for n in p.iter(WORD + "instrText"))
    assert "TOC" in codes and "PAGEREF" in codes
    titles = [part.text for part in base.segments if part.kind == "heading"]
    entries = [line for line in lines[-toc:] if line and line[-1].isdigit()]
    for title, number, entry in zip(titles, pages, entries, strict=True):
        assert entry.split(title, 1)[1].strip(" .…\t") == str(number)
    with ZipFile(BytesIO(item.files.docx)) as source:
        _headers(source)
        images = _verify_content(body, _order(base), nodes[first:], source)
    return images, risks


def _bookmarks(pdf: pymupdf.Document, base: Baseline) -> list[int]:
    headings = [s.text for s in base.segments if s.kind == "heading"]
    numbers = []
    for entry, title in zip(pdf.get_toc(), headings, strict=True):
        _, label, page = entry
        assert label == title and 1 <= page <= len(pdf)
        actual = "".join(
            chr(c[0]) for s in TRACE(pdf[page - 1]) if abs(s["size"] - 16) < 0.1 for c in s["chars"]
        )
        assert title in actual
        numbers.append(page)
    assert numbers == sorted(numbers) and numbers
    return numbers


def _marks(page: pymupdf.Page, number: int) -> None:
    assert (round(page.rect.width), round(page.rect.height)) == A4
    spans = TRACE(page)
    assert not [s for s in spans if s["bbox"][3] < HEADER_END and s["chars"]]
    foot = [s for s in spans if s["bbox"][1] > FOOTER_START]
    assert "".join(chr(c[0]) for s in foot for c in s["chars"]) == str(number)
    assert STAMP not in _compact(TEXT(page))


def verify(base: Baseline, item: Pair, result: Extraction, config: LayoutConfig) -> int:
    """独立核对同一对候选成品。即使只发布一种格式，也须复验双份文档。"""
    assert set(result.checks) == REQUIRED and result.config == config
    assert result.segments == base.segments
    with OPEN(stream=item.files.pdf, filetype="pdf") as pdf:
        numbers = _bookmarks(pdf, base)
        images, risks = _word(base, item, numbers, config)
        assert len(pdf) == len(result.pages)
        first = _compact(TEXT(pdf[0]))
        assert (RISK_TITLE in first) == bool(risks)
        assert all(_compact(risk) in first for risk in risks)
        actual = []
        pictures = []
        fonts: set[str] = set()
        for index in range(len(pdf)):
            page = pdf[index]
            _marks(page, index + 1)
            assert result.pages[index].number == index + 1
            if index + 1 < numbers[0]:
                continue
            if page.get_image_info():
                pictures.append(_picture(page))
            else:
                actual.append(_body(page, fonts))
        assert pictures == images and len(images) == len(base.originals)
        assert fonts == {result.actual_font} and result.actual_font
        expected = "".join(s.text for s in base.segments if s.kind != "heading")
        body = _compact("".join(actual))
        assert UPPER in body and "462.00" in body and body == _compact(expected)
        return len(pdf)
