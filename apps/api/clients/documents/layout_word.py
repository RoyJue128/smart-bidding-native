# 仅排版已冻结的文字和证据页，编写原文、计算金额和判断条款均由上游负责。
# XML 标记只记录角色、坐标及附件摘要，文字证明从成品独立提取。
import json
from collections.abc import Iterable
from dataclasses import asdict
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from itertools import groupby

from docx import Document
from docx.document import Document as Word
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from apps.api.clients.documents.layout_office import LIMIT, raster
from apps.api.domain.layouts import WATERMARK, Assembly, LayoutConfig, Original, Segment

MARK = "{urn:bid:layout:v1}"
SANS = "Noto Sans CJK SC"
FONTS = {"宋体": "Noto Serif CJK SC", "仿宋": "Noto Serif CJK SC", "黑体": SANS}
SEAL = "法定代表人或授权代表签字（盖章）"
type Sections = list[tuple[str, tuple[Segment, ...]]]


def _write(p: Paragraph, text: str, size: int = 12, font: str = SANS) -> Run:
    run = p.add_run(text)
    run.font.name = font
    run.font.size = Pt(size)
    props = run._r.get_or_add_rPr()
    props.get_or_add_rFonts().set(qn("w:eastAsia"), font)
    props.append(OxmlElement("w:lang", {qn("w:eastAsia"): "zh-CN"}))
    return run


def _field(p: Paragraph, instruction: str) -> None:
    run = p.add_run()
    run._r.append(OxmlElement("w:fldChar", {qn("w:fldCharType"): "begin"}))
    code = OxmlElement("w:instrText")
    code.text = instruction
    run._r.append(code)
    run._r.append(OxmlElement("w:fldChar", {qn("w:fldCharType"): "separate"}))


def _end(p: Paragraph) -> None:
    p.add_run()._r.append(OxmlElement("w:fldChar", {qn("w:fldCharType"): "end"}))


def _paper(doc: Word, config: LayoutConfig) -> None:
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = section.bottom_margin = Cm(2.54)
    section.top_margin = Cm(float(Decimal(config.margin_top)))
    section.header_distance = Cm(0.32)
    head = section.header.paragraphs[0]
    head.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _write(head, WATERMARK, 10).font.color.rgb = RGBColor.from_string("9E4741")
    foot = section.footer.paragraphs[0]
    foot.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _field(foot, " PAGE ")
    _end(foot)
    doc.styles.add_style("BidText" + config.font_label, WD_STYLE_TYPE.PARAGRAPH)


def _front(doc: Word, source: Assembly) -> None:
    for n, (text, size) in enumerate(
        (("投 标 文 件", 28), (source.title, 21), (source.code, 14), (source.package, 16))
    ):
        p = doc.add_paragraph()
        p._p.set(MARK + "role", "cover")
        p.paragraph_format.space_before = Cm(4 if not n else 1)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _write(p, text, size).bold = True
    if source.config.show_seal_box:
        box = doc.add_paragraph()
        box._p.set(MARK + "role", "seal")
        box.paragraph_format.space_before = Cm(3)
        box.alignment = WD_ALIGN_PARAGRAPH.CENTER
        borders = OxmlElement("w:pBdr")
        for edge in ("top", "left", "bottom", "right"):
            borders.append(
                OxmlElement(
                    "w:" + edge, {qn("w:val"): "single", qn("w:sz"): "5", qn("w:space"): "16"}
                )
            )
        box._p.get_or_add_pPr().append(borders)
        _write(box, SEAL, 11)


def _toc(doc: Word, chapters: Sections) -> None:
    p = doc.add_paragraph()
    p._p.set(MARK + "role", "toc")
    p.paragraph_format.page_break_before = True
    _write(p, "目录", 20)
    for index, (_, items) in enumerate(chapters):
        p = doc.add_paragraph()
        p._p.set(MARK + "role", "toc")
        if index == 0:
            _field(p, r' TOC \o "1-1" \h \z ')
        p.paragraph_format.tab_stops.add_tab_stop(
            Cm(15.4), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS
        )
        _write(p, items[0].text + "\t")
        _field(p, f" PAGEREF bid{index} ")
        _write(p, "1")._r.set(MARK + "page", str(index))
        _end(p)
    _end(p)


def _heading(doc: Word, item: Segment, index: int) -> None:
    p = doc.add_paragraph(style="Heading 1")
    p._p.set(MARK + "role", "heading")
    p._p.set(MARK + "section", item.section)
    p.paragraph_format.page_break_before = True
    p._p.append(
        OxmlElement("w:bookmarkStart", {qn("w:id"): str(index), qn("w:name"): f"bid{index}"})
    )
    _write(p, item.text, 16).bold = True
    p._p.append(OxmlElement("w:bookmarkEnd", {qn("w:id"): str(index)}))


def _content(p: Paragraph, item: Segment, config: LayoutConfig) -> None:
    p.style = "BidText" + config.font_label
    p._p.set(MARK + "role", item.kind)
    p._p.set(MARK + "section", item.section)
    p._p.set(MARK + "row", str(item.row))
    p._p.set(MARK + "column", str(item.column))
    p.paragraph_format.line_spacing = float(Decimal(config.line_height))
    p.paragraph_format.space_after = Pt(4)
    _write(p, item.text, 12, FONTS[config.font_label])


def _table(doc: Word, items: Iterable[Segment], config: LayoutConfig) -> None:
    rows = [tuple(group) for _, group in groupby(items, key=lambda item: item.row)]
    table = doc.add_table(rows=0, cols=max(map(len, rows)))
    table.style = "Table Grid"
    table.autofit = False
    for row in rows:
        line = table.add_row()
        # 能在下一页放下的行整体换页，避免后列先于首列余文绘制。超高行仍由引擎续排。
        line._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        cells = line.cells
        if len(row) < len(cells):
            cells[len(row) - 1].merge(cells[-1])
        for index, item in enumerate(row):
            if item.column != index + 1:
                raise ValueError
            _content(cells[index].paragraphs[0], item, config)


def _attachment(doc: Word, original: Original) -> int:
    ref = original.ref
    if ref.revision <= 0 or sha256(original.content).hexdigest() != ref.digest:
        raise ValueError
    data = raster(original)
    p = doc.add_paragraph()
    p._p.set(MARK + "role", "attachment")
    p._p.set(MARK + "source", json.dumps(asdict(ref), separators=(",", ":")))
    p._p.set(MARK + "sha256", sha256(data).hexdigest())
    p.paragraph_format.page_break_before = True
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pic = p.add_run().add_picture(BytesIO(data), width=Cm(15.8))
    if pic.height > Cm(20.5):
        pic.width = Cm(20.5 * pic.width / pic.height)
        pic.height = Cm(20.5)
    return len(data)


def compose(source: Assembly) -> bytes:
    """按已确认顺序装配私有文档，返回 DOCX 字节。空章、重复章或附件不一致拒绝。"""
    doc = Document()
    _paper(doc, source.config)
    _front(doc, source)
    chapters = [
        (key, tuple(items)) for key, items in groupby(source.segments, key=lambda s: s.section)
    ]
    keys = {key for key, _ in chapters}
    if (
        not keys
        or len(keys) != len(chapters)
        or any(o.ref.section not in keys for o in source.originals)
    ):
        raise ValueError
    _toc(doc, chapters)
    total = 0
    for index, (key, items) in enumerate(chapters):
        if items[0].kind != "heading" or not items[0].text:
            raise ValueError
        _heading(doc, items[0], index)
        _body(doc, items[1:], source.config)
        for original in source.originals:
            if original.ref.section == key:
                total += _attachment(doc, original)
        if total > LIMIT:
            raise ValueError
    buf = BytesIO()
    doc.save(buf)
    if buf.tell() > LIMIT:
        raise ValueError
    return buf.getvalue()


def _body(doc: Word, items: tuple[Segment, ...], config: LayoutConfig) -> None:
    for kind, group in groupby(items, key=lambda s: s.kind):
        if kind == "paragraph":
            for item in group:
                _content(doc.add_paragraph(), item, config)
        elif kind == "cell":
            _table(doc, group, config)
        else:
            raise ValueError
