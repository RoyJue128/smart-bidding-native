# 用无网 Office 真实成品验证正式文档与水印草稿隔离、风险首页和重排目录。
# 仅构造合成输入，检查真实绘制和回读，不把适配器输出当作审批结果。
from collections.abc import Callable
from dataclasses import replace
from io import BytesIO

import pymupdf
import pytest
from docx import Document

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.clients.documents.finalize import LocalFinalizer, _inspect, _prepare
from apps.api.clients.documents.layout_office import convert
from apps.api.clients.documents.layout_pdf import heading_pages
from apps.api.domain.errors import BusinessError
from apps.api.domain.layouts import WATERMARK, Assembly
from apps.api.domain.review import Notice
from tests.test_render import sample

_OPEN: Callable[..., pymupdf.Document] = pymupdf.open
_RISKS = ("合成问题甲，已由人工明确核对并记载处理理由。", "合成问题乙，存在遗留风险并已确认。")
_TITLE = "未闭环风险自查提示页"


@pytest.fixture(scope="module")
def draft() -> tuple[Assembly, bytes]:
    """从合成范本、报价表和扫描件生成实际草稿，失败拒绝。"""
    source = sample()
    return source, LocalRenderer().assemble(source)


@pytest.mark.parametrize("notice", [(), _RISKS])
def test_formal_output(draft: tuple[Assembly, bytes], notice: tuple[str, ...]) -> None:
    source, content = draft
    word = _prepare(content, notice)
    pdf = convert(word)
    result = _inspect(word, pdf, notice)
    assert result.segments == source.segments and result.config == source.config
    assert result.actual_font and {"templates", "amounts", "pdfText", "toc", "attachments"} <= set(
        result.checks
    )
    shift = int(bool(notice))
    assert heading_pages(pdf) == (3 + shift, 5 + shift)
    assert result.pages[3 + shift].attachment == source.originals[0].ref
    doc = Document(BytesIO(word))
    assert all(not p.text for p in doc.sections[0].header.paragraphs)
    assert (doc.paragraphs[0].text == _TITLE) == bool(notice)
    with _OPEN(stream=pdf, filetype="pdf") as pages:
        assert all(WATERMARK not in page.get_text() for page in pages)
        first = pages[0].get_text()
        assert (_TITLE in first) == bool(notice)
        assert all(line in first for line in notice)
    with pytest.raises(BusinessError):
        LocalRenderer().inspect(word, pdf)
    with pytest.raises(BusinessError):
        _inspect(word, pdf, () if notice else _RISKS)


def test_draft_cannot_pass_as_final(draft: tuple[Assembly, bytes]) -> None:
    _, content = draft
    with pytest.raises(BusinessError):
        _inspect(content, convert(content), ())


def test_real_notice_binding(draft: tuple[Assembly, bytes]) -> None:
    source, raw = draft
    adapter = LocalFinalizer()
    item = Notice(
        "risk-01", "合成核对项", "确认接受合成的测试风险", "测试人员", "2026-01-05T03:00:00+00:00"
    )
    files = adapter.finalize(raw, (item,))
    result = adapter.inspect(files.docx, files.pdf, (item,))
    assert result.segments == source.segments
    assert {"noDraft", "riskPage"} <= set(result.checks) and "watermark" not in result.checks
    with pytest.raises(BusinessError):
        adapter.inspect(files.docx, files.pdf, (replace(item, issue="risk-02"),))
    with pytest.raises(BusinessError):
        adapter.inspect(files.docx, convert(raw), (item,))
    # 不能只核验默认页眉。即使 PDF 无水印，另一种 DOCX 首页页眉仍能带出草稿字样。
    word = Document(BytesIO(files.docx))
    word.sections[0].different_first_page_header_footer = True
    word.sections[0].first_page_header.paragraphs[0].text = WATERMARK
    altered = BytesIO()
    word.save(altered)
    with pytest.raises(BusinessError):
        adapter.inspect(altered.getvalue(), files.pdf, (item,))
