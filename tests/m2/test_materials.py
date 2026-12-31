"""验证临时输入具备预标证书、缺页和清洗条件，文件可独立读取。
本层不执行生产 OCR，不把生成文件或原始内容附在失败记录中。
"""

from collections.abc import Callable
from io import BytesIO
from zipfile import ZipFile

import pymupdf

from tests.m2.limits import sized
from tests.m2.materials import LEGACY, certificate, contract, history, scan

OPEN: Callable[..., pymupdf.Document] = pymupdf.open
DECODE: Callable[[bytes], pymupdf.Pixmap] = pymupdf.Pixmap


def test_two_page_contract_lacks_scope() -> None:
    with OPEN(stream=contract().body, filetype="pdf") as doc:
        assert doc.page_count == 2
        first, second = (str(page.get_text()).replace(" ", "") for page in doc)
        assert "PERF-006" in first and "盖章" in first
        assert "签订日期" in second and "供货范围" not in first + second


def test_certificate_and_real_raster() -> None:
    with OPEN(stream=certificate().body, filetype="pdf") as doc:
        line = str(doc[0].get_text()).replace(" ", "")
        assert "CERT-004" in line and "2026-03-01" in line
    for kind in ("png", "jpg"):
        image = DECODE(scan(kind).body)
        assert image.width >= 1000 and image.height >= 700
        assert len(set(image.samples)) > 1


def test_legacy_markers_present_in_source_only() -> None:
    with ZipFile(BytesIO(history().body)) as doc:
        assert doc.testzip() is None
        assert set(doc.namelist()) == {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
        content = doc.read("word/document.xml").decode()
        assert all(field in content for field in LEGACY)
        assert "第一章" in content and "第二章" in content


def test_size_fixture_preserves_payload() -> None:
    size = 262_145
    picture = scan()
    marker = sized(picture, size)
    assert len(marker.body) == size
    assert DECODE(picture.body).digest == DECODE(marker.body).digest
    document = sized(certificate(), size)
    assert len(document.body) == size
    with OPEN(stream=document.body, filetype="pdf") as parsed:
        assert not parsed.is_repaired and parsed.page_count == 1
        assert "CERT-004" in parsed[0].get_text()
