# 用合成合同页和表格经过本机 Office，按实物验证分页、字形与零字差异。
# 破坏样本只改临时内存副本。不在测试日志中打印正文、附件或成品。
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from io import BytesIO

import pymupdf
import pytest
from docx import Document

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.clients.documents.parse import WORD
from apps.api.domain.layouts import (
    WATERMARK,
    Assembly,
    Attachment,
    LayoutConfig,
    Original,
    Segment,
)

_OPEN: Callable[..., pymupdf.Document] = pymupdf.open
CHECKS = {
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
}


def sample() -> Assembly:
    """生成两章一页附件的真实合成源，用于排版和持久化验收。"""
    with _OPEN() as source:
        page = source.new_page()
        page.insert_text((42, 60), "附件甲", fontname="china-s")
        raw = bytes(source.tobytes())
    ref = Attachment("legal", 1, 1, 1, sha256(raw).hexdigest())
    segments = (
        Segment("legal", "heading", 0, 0, "授权委托书"),
        Segment("legal", "paragraph", 1, 0, "  本授权书仅作验证。"),
        Segment("legal", "paragraph", 2, 0, ""),
        Segment("legal", "paragraph", 3, 0, "我方确认下列事项。  "),
        Segment("offer", "heading", 0, 0, "投标报价表"),
        Segment("offer", "cell", 1, 1, "设备"),
        Segment("offer", "cell", 1, 2, "单价（万元）"),
        Segment("offer", "cell", 2, 1, "测试项目"),
        Segment("offer", "cell", 2, 2, "12.3400"),
    )
    return Assembly(
        "模拟项目",
        "A001",
        "第一包",
        LayoutConfig(),
        segments,
        (Original(ref, "application/pdf", raw),),
    )


@pytest.fixture(scope="module")
def artifacts() -> tuple[Assembly, bytes, bytes]:
    """按实际适配器装配合成源并转换。缺少运行环境时失败。"""
    source = sample()
    renderer = LocalRenderer()
    content = renderer.assemble(source)
    return source, content, renderer.render(content)


def _embedded(pdf: bytes, family: str) -> str:
    with _OPEN(stream=pdf, filetype="pdf") as doc:
        names = {entry[3].split("+")[-1] for entry in doc[2].get_fonts()}
        (name,) = [value for value in names if value.startswith(family) and "Regular" in value]
        return str(name)


def test_evidence(artifacts: tuple[Assembly, bytes, bytes]) -> None:
    source, content, pdf = artifacts
    result = LocalRenderer().inspect(content, pdf)
    assert set(result.checks) == CHECKS
    assert result.segments == source.segments
    assert result.config == source.config
    assert result.actual_font == _embedded(pdf, "NotoSerifCJK")
    assert tuple(p.area for p in result.pages) == ("cover", "cover", "body", "attachment", "body")
    assert result.pages[3].attachment == source.originals[0].ref
    with _OPEN(stream=pdf, filetype="pdf") as doc:
        assert all(WATERMARK in page.get_text() for page in doc)


@pytest.mark.parametrize("fault", ["letter", "order", "cell", "attachment"])
def test_docx_changes(artifacts: tuple[Assembly, bytes, bytes], fault: str) -> None:
    source, content, pdf = artifacts
    doc = Document(BytesIO(content))
    lines = [p for p in doc.paragraphs if p.style and p.style.name.startswith("BidText")]
    if fault == "letter":
        lines[0].text = lines[0].text[:-1]
    if fault == "order":
        lines[0]._p.addprevious(lines[2]._p)
    if fault == "cell":
        doc.tables[-1].cell(1, 1).text = ""
    if fault == "attachment":
        doc.inline_shapes[0]._inline.getparent().remove(doc.inline_shapes[0]._inline)
    out = BytesIO()
    doc.save(out)
    result = LocalRenderer().inspect(out.getvalue(), pdf)
    if fault == "attachment":
        assert "attachments" not in result.checks
        assert all(p.attachment is None for p in result.pages)
    else:
        assert result.segments != source.segments


def test_missing_pdf_page(artifacts: tuple[Assembly, bytes, bytes]) -> None:
    source, content, pdf = artifacts
    with _OPEN(stream=pdf, filetype="pdf") as doc:
        doc.delete_page(3)
        changed = bytes(doc.tobytes())
    result = LocalRenderer().inspect(content, changed)
    assert result.segments == source.segments
    assert "attachments" not in result.checks
    assert not any(p.attachment for p in result.pages)


def test_mixed_originals_and_ragged_tables() -> None:
    source = sample()
    word = Document()
    word.add_paragraph("合成原件")
    insert_break: Callable[[], object] = word.add_page_break
    insert_break()
    word.add_paragraph("第二页")
    stream = BytesIO()
    word.save(stream)
    with _OPEN(stream=source.originals[0].content, filetype="pdf") as doc:
        pix = doc[0].get_pixmap()
        raw = (
            (pix.tobytes("png"), "image/png", 1),
            (pix.tobytes("jpeg"), "image/jpeg", 1),
            (stream.getvalue(), WORD, 2),
        )
    originals = []
    for index, (data, mime, number) in enumerate(raw, 1):
        ref = Attachment("legal", index, 1, number, sha256(data).hexdigest())
        originals.append(Original(ref, mime, data))
    lines = (
        "数量和单价",
        "投标总价（万元）｜462.00｜肆佰陆拾贰万元整",
        "名称｜数量｜万元单价｜万元小计｜计价范围",
        "组合设备甲乙丙丁｜1.00｜462.0000｜462.00｜计入总价",
        "项目报价｜已满足｜合成合同和清单｜",
    )
    cells = tuple(
        Segment("offer", "cell", i, j, c)
        for i, line in enumerate(lines, 1)
        for j, c in enumerate(line.split("｜"), 1)
    )
    config = LayoutConfig("1.00", "仿宋", "1.25", True)
    source = replace(
        source, originals=tuple(originals), segments=source.segments[:5] + cells, config=config
    )
    renderer = LocalRenderer()
    content = renderer.assemble(source)
    result = renderer.inspect(content, renderer.render(content))
    assert result.segments == source.segments and result.config == config
    assert set(result.checks) == CHECKS
    assert [p.attachment for p in result.pages if p.attachment] == [o.ref for o in originals]


def test_new_style() -> None:
    source = sample()
    config = LayoutConfig("3.00", "黑体", "1.75", False)
    extra = tuple(Segment("legal", "paragraph", i, 0, "连续段落。") for i in range(4, 75))
    source = replace(
        source,
        config=config,
        segments=(*source.segments[:4], *extra, *source.segments[4:]),
        originals=(),
    )
    renderer = LocalRenderer()
    docx = renderer.assemble(source)
    pdf = renderer.render(docx)
    result = renderer.inspect(docx, pdf)
    assert result.segments == source.segments
    assert result.config == config and set(result.checks) == CHECKS
    assert result.actual_font == _embedded(pdf, "NotoSansCJK") and len(result.pages) > 4
