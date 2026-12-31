"""直接读取 DOCX 的正文部件、表格网格、书签域和图片关系。
不调用生产复验器，标记只用于定位，文字和图像均从实物重新取得。
"""

import json
import re
from collections import defaultdict
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from xml.etree.ElementTree import Element
from zipfile import ZipFile

from apps.api.domain.layouts import LayoutConfig, Original, Segment
from tests.m3.materials import OPEN
from tests.m3.sources import PNG, SCALE
from tests.m6.baseline import Baseline
from tests.m6.damage import WORD, document, xml

BID = "{urn:bid:layout:v1}"
IMAGE = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
MAX_SIDE = 1800
type Pixels = tuple[int, int, str]


def fingerprint(width: int, height: int, samples: bytes) -> Pixels:
    """按宽、高及 RGB 像素复核图片，不依赖文件名和压缩格式。"""
    assert len(samples) == width * height * 3
    prefix = f"{width}/{height}/".encode("ascii")
    return width, height, sha256(prefix + samples).hexdigest()


def _original(item: Original) -> Pixels:
    assert item.mime == "application/pdf"
    with OPEN(stream=item.content, filetype="pdf") as source:
        page = source[item.ref.page - 1]
        scale = MAX_SIDE / max(page.rect.width, page.rect.height)
        pixmap = page.get_pixmap(matrix=SCALE(scale, scale), alpha=False, annots=False)
        return fingerprint(pixmap.width, pixmap.height, bytes(pixmap.samples))


def _image(file: ZipFile, paragraph: Element, item: Original) -> Pixels:
    ref = item.ref
    # 附件所属章节由物理插入位置与完整 source 引用共同验证。
    assert paragraph.get(BID + "section", ref.section) == ref.section
    assert json.loads(paragraph.attrib[BID + "source"]) == asdict(ref)
    [anchor] = paragraph.iter(IMAGE)
    rels = xml(file.read("word/_rels/document.xml.rels"))
    [record] = [row for row in rels if row.get("Id") == anchor.attrib[EMBED]]
    assert record.get("TargetMode", "Internal") == "Internal"
    target = record.attrib["Target"]
    assert re.fullmatch(r"media/[\w.-]+\.png", target)
    data = file.read("word/" + target)
    assert sha256(data).hexdigest() == paragraph.attrib[BID + "sha256"]
    pixmap = PNG(data)
    result = fingerprint(pixmap.width, pixmap.height, bytes(pixmap.samples))
    assert result == _original(item)
    return result


def _text(paragraph: Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == WORD + "t":
            parts.append(node.text or "")
        elif node.tag == WORD + "tab":
            parts.append("\t")
        elif node.tag == WORD + "br":
            assert node.get(WORD + "type") == "page"
        else:
            assert node.tag not in {WORD + "delText", WORD + "vanish", WORD + "instrText"}
    return "".join(parts)


def _grid(body: Element) -> dict[Element, tuple[int, int]]:
    # 行标签不决定实际顺序。直接按表格网格遍历，连空单元格也占有列号。
    cells: dict[Element, tuple[int, int]] = {}
    for table in body.iter(WORD + "tbl"):
        rows = table.findall(WORD + "tr")
        assert rows
        for row in rows:
            assert row.find(WORD + "trPr/" + WORD + "cantSplit") is not None
            entries = row.findall(WORD + "tc")
            assert entries
            for column, cell in enumerate(entries, 1):
                [paragraph] = cell.findall(WORD + "p")
                cells[paragraph] = (id(row), column)
    return cells


def _part(node: Element, kind: str) -> Segment:
    section = node.attrib[BID + "section"]
    row = int(node.get(BID + "row", "0"))
    column = int(node.get(BID + "column", "0"))
    return Segment(section, kind, row, column, _text(node))


def _order(before: Baseline) -> list[Segment | Original]:
    result: list[Segment | Original] = []
    by_section: dict[str, list[Original]] = defaultdict(list)
    for original in before.originals:
        by_section[original.ref.section].append(original)
    for index, part in enumerate(before.segments, 1):
        result.append(part)
        if index == len(before.segments) or before.segments[index].section != part.section:
            result.extend(by_section.pop(part.section, []))
    assert not by_section
    return result


def _verify_content(
    body: Element, expected: list[Segment | Original], nodes: list[Element], file: ZipFile
) -> list[Pixels]:
    grid = _grid(body)
    rows: dict[tuple[str, int], int] = {}
    images: list[Pixels] = []
    for paragraph, item in zip(nodes, expected, strict=True):
        kind = paragraph.attrib[BID + "role"]
        if isinstance(item, Original):
            assert kind == "attachment"
            images.append(_image(file, paragraph, item))
            continue
        assert _part(paragraph, kind) == item
        if kind == "cell":
            row, column = grid.pop(paragraph)
            assert column == item.column
            assert rows.setdefault((item.section, item.row), row) == row
        else:
            assert paragraph not in grid
    assert not grid and len(set(rows.values())) == len(rows)
    assert len(list(body.iter(IMAGE))) == len(images)
    return images


def _style(body: Element, nodes: list[Element], config: LayoutConfig) -> None:
    [margin] = body.iter(WORD + "pgMar")
    # Word 以二十分之一磅存储页边距，每英寸 1440 个单位。
    top = round(Decimal(config.margin_top) * 1440 / Decimal("2.54"))
    assert int(margin.attrib[WORD + "top"]) == top
    assert all(margin.get(WORD + side) == "1440" for side in ("bottom", "left", "right"))
    expected = str(int(Decimal(config.line_height) * 240))
    for p in nodes:
        if p.get(BID + "role") not in {"cell", "paragraph"}:
            continue
        [style] = p.iter(WORD + "pStyle")
        [spacing] = p.iter(WORD + "spacing")
        assert style.get(WORD + "val") == "BidText" + config.font_label
        assert spacing.get(WORD + "lineRule") == "auto" and spacing.get(WORD + "line") == expected
        sizes = list(p.iter(WORD + "sz"))
        assert sizes and all(size.get(WORD + "val") == "24" for size in sizes)


def verify_docx(
    before: Baseline, content: bytes, pages: list[int], config: LayoutConfig
) -> list[Pixels]:
    """核对正文每一段、单元格、图页、封面与目录。目录页码另与 PDF 书签交叉检查。"""
    body = document(content)
    nodes = list(body.iter(WORD + "p"))
    _style(body, nodes, config)
    assert list(body.iter(WORD + "t")) == [t for p in nodes for t in p.iter(WORD + "t")]
    roles = [node.get(BID + "role") for node in nodes]
    index = roles.index("heading")
    assert roles[:4] == ["cover"] * 4 and "toc" in roles[:index]
    assert ("seal" in roles[:index]) == config.show_seal_box
    assert all(role in {"cover", "seal", "toc"} for role in roles[:index])
    toc = [node for node in nodes[:index] if node.get(BID + "role") == "toc"]
    assert roles[:index] == ["cover"] * 4 + ["seal"] * int(config.show_seal_box) + ["toc"] * len(
        toc
    )
    codes = " ".join(n.text or "" for p in toc for n in p.iter(WORD + "instrText"))
    assert "TOC" in codes and "PAGEREF" in codes
    titles = [part.text for part in before.segments if part.kind == "heading"]
    entries = ["".join(n.text or "" for n in p.iter(WORD + "t")) for p in toc]
    lines = [line for line in entries if re.search(r"[0-9]+$", line)]
    for line, title, page in zip(lines, titles, pages, strict=True):
        position = line.index(title) + len(title)
        assert line[position:].strip(" .…\t") == str(page)
    with ZipFile(BytesIO(content)) as file:
        return _verify_content(body, _order(before), nodes[index:], file)
