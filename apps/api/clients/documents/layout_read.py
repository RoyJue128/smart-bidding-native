# 从生成的 DOCX 逐节点回读，包括空段、实际单元格顺序和关系指向的扫描页。
# 不接收装配输入，不把索引中的说明文字当正文，也不使用目录序号推定源页。
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.document import Document as Word
from docx.shared import Cm, Pt
from docx.table import Table
from docx.text.paragraph import Paragraph
from pydantic import TypeAdapter

from apps.api.clients.documents.layout_office import LIMIT
from apps.api.clients.documents.layout_word import FONTS, MARK, SEAL
from apps.api.domain.layouts import WATERMARK, Attachment, LayoutConfig, Segment

_REF = TypeAdapter(Attachment)


@dataclass
class Reading:
    segments: list[Segment] = field(default_factory=list)
    images: list[tuple[Attachment, bytes]] = field(default_factory=list)
    cover: list[str] = field(default_factory=list)
    toc: list[str] = field(default_factory=list)
    styles: set[tuple[str, str]] = field(default_factory=set)
    final: bool = False
    notice: list[str] = field(default_factory=list)
    seal: bool = False
    valid: bool = True
    intact: bool = True
    section: str = ""
    config: LayoutConfig | None = None


def _open(data: bytes) -> Word:
    with ZipFile(BytesIO(data)) as archive:
        size = sum(entry.file_size for entry in archive.infolist())
        if len(data) > LIMIT or size > LIMIT * 3 or len(archive.namelist()) > 4096:
            raise ValueError
    return Document(BytesIO(data))


def number_toc(data: bytes, numbers: tuple[int, ...]) -> bytes:
    """用首轮 PDF 实际书签页填充 DOCX 目录的页码域缓存，数量不一致时拒绝。"""
    doc = _open(data)
    fields = [r for p in doc.paragraphs for r in p.runs if r._r.get(MARK + "page") is not None]
    for run, num in zip(fields, numbers, strict=True):
        run.text = str(num)
    buf = BytesIO()
    doc.save(buf)
    if buf.tell() > LIMIT:
        raise ValueError
    return buf.getvalue()


def _picture(doc: Word, p: Paragraph, reading: Reading) -> None:
    ref = _REF.validate_json(p._p.get(MARK + "source", ""), strict=True)
    if ref.section != reading.section or p.text or ref.page < 1:
        raise ValueError
    links = p._p.xpath(".//a:blip/@r:embed")
    if len(links) != 1 or links[0] not in doc.part.related_parts:
        reading.intact = False
        return
    data = doc.part.related_parts[links[0]].blob
    if sha256(data).hexdigest() != p._p.get(MARK + "sha256"):
        reading.intact = False
        return
    reading.images.append((ref, data))


def _style(p: Paragraph, reading: Reading) -> None:
    name = p.style.name if p.style else ""
    label = name.removeprefix("BidText")
    spacing = p.paragraph_format.line_spacing
    if label not in FONTS or spacing not in (1.25, 1.5, 1.75):
        reading.valid = False
        return
    reading.styles.add((label, str(spacing)))
    for run in p.runs:
        east = run._r.xpath("./w:rPr/w:rFonts/@w:eastAsia")
        if run.font.size != Pt(12) or east != [FONTS[label]] or run.font.hidden:
            reading.valid = False


def _paragraph(p: Paragraph, reading: Reading, kind: str) -> None:
    section = p._p.get(MARK + "section", "")
    if kind == "heading":
        reading.section = section
        reading.segments.append(Segment(section, kind, 0, 0, p.text))
        return
    if section != reading.section or not section or kind not in {"cell", "paragraph"}:
        raise ValueError
    _style(p, reading)
    row = int(p._p.get(MARK + "row", ""))
    col = int(p._p.get(MARK + "column", ""))
    reading.segments.append(Segment(section, kind, row, col, p.text))


def _cells(table: Table, reading: Reading) -> None:
    for row_index, row in enumerate(table.rows, 1):
        previous = None
        for col_index, cell in enumerate(row.cells, 1):
            if cell._tc is previous:
                continue
            previous = cell._tc
            (p,) = cell.paragraphs
            if cell.tables:
                raise ValueError
            if p._p.get(MARK + "role") != "cell":
                # 直接清空单元格会重建段落。只报告物理坐标和实物文字，缺标记不出样式证明。
                reading.valid = False
                reading.segments.append(
                    Segment(reading.section, "cell", row_index, col_index, p.text)
                )
                continue
            _paragraph(p, reading, "cell")


def _line(doc: Word, p: Paragraph, reading: Reading) -> None:
    role = p._p.get(MARK + "role", "")
    if role == "attachment":
        _picture(doc, p, reading)
    elif role in {"heading", "paragraph"}:
        _paragraph(p, reading, role)
    elif reading.section:
        raise ValueError
    elif role == "risk" and reading.final and not reading.cover and not reading.toc:
        reading.notice.append(p.text)
    elif role == "cover":
        reading.cover.append(p.text)
    elif role == "seal" and p.text == SEAL and not reading.seal:
        reading.seal = True
        if len(p._p.xpath("./w:pPr/w:pBdr/*")) != 4:
            reading.valid = False
    elif role == "toc":
        reading.toc.append(p.text)
    else:
        raise ValueError


def _settings(doc: Word, result: Reading) -> LayoutConfig | None:
    (page,) = doc.sections
    if len(result.styles) != 1 or not page.top_margin or not result.valid:
        return None
    sizes = (
        page.page_width,
        page.page_height,
        page.left_margin,
        page.right_margin,
        page.bottom_margin,
    )
    if any(
        not v or abs(v - Cm(n)) > 640
        for v, n in zip(sizes, (21, 29.7, 2.54, 2.54, 2.54), strict=True)
    ):
        return None
    label, height = next(iter(result.styles))
    return LayoutConfig(f"{page.top_margin.cm:.2f}", label, height, result.seal)


def _formal_margins(doc: Word) -> None:
    # 本机装配只生成一套默认页眉页脚。拒绝替换首页、偶数页或在页码域外夹带内容。
    refs = doc._element.xpath(".//w:headerReference|.//w:footerReference")
    if len(refs) != 2 or doc._element.xpath(
        './/w:headerReference[@w:type!="default"]|.//w:footerReference[@w:type!="default"]'
    ):
        raise ValueError
    (page,) = doc.sections
    if page.header._element.xpath(".//w:r|.//w:tbl|.//w:pict|.//w:drawing"):
        raise ValueError
    footer = page.footer._element
    if footer.xpath(".//w:t|.//w:tbl|.//w:pict|.//w:drawing"):
        raise ValueError
    if footer.xpath(".//w:instrText/text()") != [" PAGE "]:
        raise ValueError


def read_word(data: bytes, *, final: bool = False) -> Reading:
    """回读私有成品，返回可逐项核验的文字、版式与图像，无法证实结构时拒绝。"""
    doc = _open(data)
    if final:
        _formal_margins(doc)
    result = Reading(final=final)
    for node in doc.iter_inner_content():
        if isinstance(node, Table):
            _cells(node, result)
        else:
            _line(doc, node, result)
    if not result.section:
        raise ValueError
    result.intact = result.intact and len(doc.inline_shapes) == len(result.images)
    if not doc._element.xpath('.//w:instrText[contains(text()," TOC ")]'):
        raise ValueError
    (header,) = doc.sections[0].header.paragraphs
    if header.text != ("" if final else WATERMARK):
        raise ValueError
    allowed = doc._element.xpath("./w:body/*[not(self::w:p or self::w:tbl or self::w:sectPr)]")
    if allowed or doc._element.xpath(".//w:vanish|.//w:del|.//w:ins|.//w:txbxContent"):
        raise ValueError
    result.config = _settings(doc, result)
    return result
