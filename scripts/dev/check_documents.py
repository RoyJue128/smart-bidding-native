# 在相同的已脱敏单页上实测两个候选，另测本机嵌入和带水印预览。
# 只输出计数、资源和耗时，不打印文档内容、原件地址、向量或身份。
import math
import re
import resource
import sys
import time
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pymupdf

from apps.api.clients.documents.ocr import PADDLE, RAPID, measure_scan
from apps.api.clients.documents.parse import WORD, LocalDocuments
from apps.api.clients.documents.preview import LocalPreview
from apps.api.clients.embeddings import LocalEmbeddings

SAMPLE = Path("sample_data/tender_sample_01.md")
COUNT = 5


def _normalize(raw: str) -> str:
    return re.sub(r"[\s*#]", "", raw).casefold()


def _scan() -> bytes:
    source = LocalPreview.from_sample(
        org_id="org-01", project_id="project-01", revision=1, stage=1, confirmed_through=0
    )
    anchor = source.lookup("org-01", "project-01", "anchor-01")
    if anchor is None:
        raise ValueError("未定位到脱敏样本页")
    return source.render(anchor, "P3-LAB")


def _compare(image: str, scan: bytes) -> int:
    expected = SAMPLE.read_text().splitlines()[2 : 2 + COUNT]
    if len(expected) != COUNT or not all(_normalize(x) for x in expected):
        raise ValueError("脱敏样本字段不完整")
    start = time.monotonic()
    rows, peak = measure_scan(scan, image)
    seconds = time.monotonic() - start
    text = _normalize("".join(row for row, _ in rows))
    matched = sum(_normalize(x) in text for x in expected)
    # 独立记录去掉行首列表符号后的命中，不能用这个数字代替整行核对。
    body = sum(_normalize(x.lstrip("- ")) in text for x in expected)
    print(
        image,
        "lines",
        matched,
        "of",
        COUNT,
        "without_bullet",
        body,
        "elapsed_s",
        round(seconds, 3),
        "cgroup_peak_bytes",
        peak,
        flush=True,
    )
    return matched


def _word() -> bytes:
    output = BytesIO()
    ns = "http://schemas.openxmlformats.org"
    with ZipFile(output, "w") as package:
        package.writestr(
            "[Content_Types].xml",
            f'<Types xmlns="{ns}/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
            f'relationships+xml"/><Override PartName="/word/document.xml" ContentType="{WORD}.'
            'main+xml"/></Types>',
        )
        package.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{ns}/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{ns}/officeDocument/2006/relationships/officeDocument"'
            ' Target="word/document.xml"/></Relationships>',
        )
        package.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{ns}/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>合成离线测试</w:t></w:r></w:p></w:body></w:document>",
        )
    return output.getvalue()


def _formats(adapter: LocalDocuments, scan: bytes) -> None:
    new_doc: Callable[[], pymupdf.Document] = pymupdf.open
    with new_doc() as doc:
        page = doc.new_page()
        page.insert_text((40, 80), "证书编号：DEMO-001", fontname="china-s")
        page.insert_text((40, 140), "有效期至：2030年1月2日", fontname="china-s")
        page = doc.new_page()
        page.insert_image(page.rect, stream=scan)
        mixed = bytes(doc.tobytes())
        encode: Callable[[str], bytes] = page.get_pixmap().tobytes
        photo = encode("jpeg")
    parsed = adapter.parse(mixed, "application/pdf", "qualification")
    if len(parsed.pages) != 2 or not parsed.pages[1] or len(parsed.fields) != 2:
        raise ValueError("混合文档扫描页或字段缺失")
    if not adapter.parse(photo, "image/jpeg", "template").fields:
        raise ValueError("照片无结果")
    if not adapter.parse(_word(), WORD, "template").fields:
        raise ValueError("文档转换无结果")
    for raw, mime, page_no in (
        (mixed, "application/pdf", 2),
        (photo, "image/jpeg", 1),
        (_word(), WORD, 1),
    ):
        adapter.preview(raw, mime, page_no, "TEST")
    print("mixed_pdf_pages", len(parsed.pages), "jpeg_pages", 1, "docx_pages", 1)


def _embeddings() -> None:
    model = LocalEmbeddings()
    start = time.monotonic()
    query = model.embed("合同供货范围")
    near = model.embed("采购合同的商品交付清单")
    far = model.embed("晴朗天气下的户外徒步")
    if len(query) != 1536 or not math.isclose(math.hypot(*query), 1.0, abs_tol=1e-5):
        raise ValueError("本机向量维数或范数异常")
    if not math.dist(query, near) < math.dist(query, far):
        raise ValueError("合成相关项排序异常")
    factor = 1 if sys.platform == "darwin" else 1024
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * factor
    print(
        "embedding_dim",
        len(query),
        "related_rank",
        1,
        "elapsed_s",
        round(time.monotonic() - start, 3),
        "process_peak_bytes",
        peak,
    )


def check_documents() -> None:
    """无参数，本机材料或结果异常即失败。独立于容量验收，不返回原始结果。"""
    scan = _scan()
    rapid = _compare(RAPID, scan)
    _compare(PADDLE, scan)
    if rapid != COUNT:
        raise ValueError("已选引擎的基准行核对未通过")
    adapter = LocalDocuments()
    parsed = adapter.parse(scan, "image/png", "template")
    if len(parsed.pages) != 1 or not parsed.fields:
        raise ValueError("扫描件无结果")
    first = adapter.preview(scan, "image/png", 1, "TEST-A")
    second = adapter.preview(scan, "image/png", 1, "TEST-B")
    if first == scan or first == second:
        raise ValueError("水印未绑定别名")
    print("scan_pages", len(parsed.pages), "watermarks", 2)
    _embeddings()
    _formats(adapter, scan)


if __name__ == "__main__":
    check_documents()
