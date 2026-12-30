"""按只读脱敏样本生成 M2 的临时上传件，原文和图片只在内存中流转。
本模块生成文件，不调用待测解析、复核、清洗或检索函数。
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pymupdf
from pydantic import BaseModel, Field, ValidationError

PROFILE = Path(__file__).resolve().parents[2] / "sample_data/bidder_profile_uav_grid_sample.json"
MAKE_DOCUMENT: Callable[[], pymupdf.Document] = pymupdf.open
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF = "application/pdf"
LEGACY = ("合成甲方有限公司", "旧库示例项目", "OLD-KB-407", "4758.21", "2024-02-03")
WIDTH, HEIGHT = 1100, 800
MARGIN, TOP, PITCH, FONT = 70, 120, 80, 36


class _Performance(BaseModel):
    code: str
    has_stamped_pages: bool
    has_date_page: bool
    has_scope_page: bool
    signed_date: date


class _Certificate(BaseModel):
    code: str
    expire_date: date | None


class _Snippet(BaseModel):
    code: str
    content: str = Field(min_length=1, max_length=4000)


class _Profile(BaseModel):
    qualifications_and_certs: list[_Certificate]
    contracts_performance: list[_Performance]
    historical_bid_snippets: list[_Snippet]


@dataclass(frozen=True, repr=False)
class Upload:
    """文件元组只交给当前测试进程，不参与日志格式化。"""

    name: str
    mime: str
    body: bytes


def _profile() -> _Profile:
    try:
        return _Profile.model_validate_json(PROFILE.read_bytes(), strict=True)
    except (OSError, ValidationError):
        raise ValueError("请核对脱敏主样本结构") from None


def _page(doc: pymupdf.Document, lines: tuple[str, ...]) -> pymupdf.Page:
    page = doc.new_page(width=WIDTH, height=HEIGHT)
    for row, line in enumerate(lines):
        if row * PITCH + TOP > HEIGHT - MARGIN or len(line) * FONT > WIDTH - 2 * MARGIN:
            raise ValueError("预标行超出测试页面")
        font = "helv" if line.isascii() else "china-s"
        page.insert_text((MARGIN, TOP + row * PITCH), line, fontsize=FONT, fontname=font)
    return page


def pdf(name: str, *pages: tuple[str, ...]) -> Upload:
    """按预标顺序在内存写入 PDF，返回上传元组。空页或越界行拒绝。"""
    if not pages or not all(pages):
        raise ValueError("缺少预标页")
    with MAKE_DOCUMENT() as doc:
        for lines in pages:
            _page(doc, lines)
        return Upload(name + ".pdf", PDF, bytes(doc.tobytes(no_new_id=True)))


def _certificate(until: date | None) -> tuple[str, ...]:
    rows = _profile().qualifications_and_certs
    original = next(row for row in rows if row.code == "CERT-004")
    if original.expire_date is None:
        raise ValueError("缺少证书到期日期")
    expiry = until or original.expire_date
    return (
        "合成检测报告",
        original.code,
        "证书编号：" + original.code,
        "发证机构：样本检测中心",
        "有效期至：" + expiry.isoformat(),
    )


def certificate(until: date | None = None) -> Upload:
    """指定可选到期日期，返回证书测试件。缺证或日期不明时失败。"""
    return pdf("report", _certificate(until))


def scan(kind: str = "png") -> Upload:
    """将样本证书转成无文字层图片，返回识别输入。拒绝未知格式。"""
    if kind not in {"png", "jpg"}:
        raise ValueError("不支持的扫描类型")
    with MAKE_DOCUMENT() as doc:
        page = _page(doc, _certificate(None))
        picture = page.get_pixmap(colorspace=pymupdf.csRGB, alpha=False)
        mime = "image/png" if kind == "png" else "image/jpeg"
        encode: Callable[[str], bytes] = picture.tobytes
        return Upload("scan." + kind, mime, encode(kind))


def contract() -> Upload:
    """返回按 PERF-006 预标的合同，样本关键页状态改变时拒绝生成。"""
    item = next(row for row in _profile().contracts_performance if row.code == "PERF-006")
    if not (item.has_stamped_pages and item.has_date_page and not item.has_scope_page):
        raise ValueError("合同预标缺页与脱敏样本不一致")
    return pdf(
        "contract",
        (item.code, "买卖双方盖章页", "双方已盖章"),
        (item.code, "合同签订日期：" + item.signed_date.isoformat()),
    )


def _word(lines: tuple[str, ...]) -> bytes:
    # 固定容器时间，确保同一请求重试使用逐字节一致的上传件。
    ns = "http://schemas.openxmlformats.org/"
    relationships = ns + "package/2006/relationships"
    main = ns + "wordprocessingml/2006/main"
    content = "".join(f"<w:p><w:r><w:t>{escape(line)}</w:t></w:r></w:p>" for line in lines)
    files = {
        "[Content_Types].xml": (
            f'<Types xmlns="{ns}package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{DOCX}.main+xml"/></Types>'
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{relationships}">'
            f'<Relationship Id="rId1" Type="{ns}officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/></Relationships>'
        ),
        "word/document.xml": (
            f'<w:document xmlns:w="{main}"><w:body>{content}<w:sectPr/></w:body></w:document>'
        ),
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, xml in files.items():
            archive.writestr(ZipInfo(name), xml.encode(), compress_type=ZIP_DEFLATED)
    return buffer.getvalue()


def history() -> Upload:
    """返回含五种旧实体的脱敏成品。样本缺失或结构变动时失败。"""
    client, project, code, price, day = LEGACY
    rows = _profile().historical_bid_snippets
    snippet = next(row for row in rows if row.code == "SNIP-UAV-01")
    lines = (
        "第一章 项目概况",
        "甲方：" + client,
        "项目名称：" + project,
        "项目编号：" + code,
        "投标报价：" + price + "元",
        "投标日期：" + day,
        "巡检完成后提供书面服务记录。",
        "第二章 服务方案",
        snippet.content,
    )
    return Upload("history.docx", DOCX, _word(lines))
