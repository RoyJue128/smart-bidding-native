# 从已授权的阶段五检查点生成独立正式件。只更换草稿页眉、生成区与目录页码。
# 不审批豁免，不给出下载权限，不重新编写已确认内容。风险行仅作为纯文本。
from dataclasses import replace
from io import BytesIO

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from apps.api.clients.documents.assemble import _PDF
from apps.api.clients.documents.layout_office import LIMIT, convert
from apps.api.clients.documents.layout_pdf import heading_pages, verify_pdf
from apps.api.clients.documents.layout_read import _open, number_toc, read_word
from apps.api.clients.documents.layout_word import MARK, _write
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import WATERMARK, Extraction
from apps.api.domain.review import RISK_TITLE, FinalFiles, Notice


def _notice(lines: tuple[str, ...]) -> tuple[str, ...]:
    if any(not line.strip() or WATERMARK in line for line in lines):
        raise BusinessError(Code.BAD)
    return (RISK_TITLE, *lines) if lines else ()


def _prepare(draft: bytes, lines: tuple[str, ...]) -> bytes:
    source = read_word(draft)
    if not source.config or not source.intact:
        raise BusinessError(Code.STALE)
    doc = _open(draft)
    doc.sections[0].header.paragraphs[0].clear()
    cover = doc.paragraphs[0]
    if cover._p.get(MARK + "role") != "cover":
        raise BusinessError(Code.STALE)
    if lines:
        cover.paragraph_format.page_break_before = True
    for index, line in enumerate(_notice(lines)):
        paragraph = cover.insert_paragraph_before()
        paragraph._p.set(MARK + "role", "risk")
        paragraph.paragraph_format.line_spacing = 1.5
        paragraph.paragraph_format.space_after = Pt(14)
        run = _write(paragraph, line, 20 if index == 0 else 12)
        if index == 0:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run.bold = True
            run.font.color.rgb = RGBColor.from_string("9E4741")
    buf = BytesIO()
    doc.save(buf)
    if buf.tell() > LIMIT:
        raise BusinessError(Code.SIZE)
    preflight = convert(buf.getvalue())
    with _PDF:
        numbers = heading_pages(preflight)
    return number_toc(buf.getvalue(), numbers)


def _inspect(docx: bytes, pdf: bytes, lines: tuple[str, ...]) -> Extraction:
    try:
        reading = read_word(docx, final=True)
        if tuple(reading.notice) != _notice(lines):
            raise BusinessError(Code.STALE)
        with _PDF:
            result = verify_pdf(reading, pdf)
        if "watermark" not in result.checks:
            raise BusinessError(Code.STALE)
        checks = tuple(c for c in result.checks if c != "watermark")
        return replace(result, checks=(*checks, "noDraft", "riskPage"))
    except BusinessError:
        raise
    except Exception:
        raise BusinessError(Code.OFFLINE) from None


def _lines(notices: tuple[Notice, ...]) -> tuple[str, ...]:
    if len({item.issue for item in notices}) != len(notices):
        raise BusinessError(Code.BAD)
    lines = []
    for item in notices:
        if not all(
            text.strip() for text in (item.issue, item.title, item.reason, item.alias, item.at)
        ):
            raise BusinessError(Code.BAD)
        lines.append(
            f"{item.issue}　{item.title}　豁免理由：{item.reason}（{item.alias} · {item.at}）"
        )
    return tuple(lines)


class LocalFinalizer:
    def finalize(self, docx: bytes, notices: tuple[Notice, ...]) -> FinalFiles:
        """输入已授权的阶段五草稿和豁免清单，返回无水印双格式候选，失败抛业务异常。"""
        try:
            word = _prepare(docx, _lines(notices))
            return FinalFiles(word, convert(word))
        except BusinessError:
            raise
        except Exception:
            raise BusinessError(Code.OFFLINE) from None

    def inspect(self, docx: bytes, pdf: bytes, notices: tuple[Notice, ...]) -> Extraction:
        """从两件实物独立核验正式首页、页眉及内容。缺失证据或风险提示不符拒绝。"""
        return _inspect(docx, pdf, _lines(notices))
