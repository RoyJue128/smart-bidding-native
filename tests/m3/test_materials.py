"""独立核实 M3 的两包、公共条款、补遗差异和原件行位置。
不调用生产解析器，不以被测接口的识别结果充当预标。
"""

from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from tests.m3.materials import OPEN, addendum, packages, raster, word


def test_shared_and_exclusive_terms_on_separate_pages() -> None:
    with OPEN(stream=packages().body, filetype="pdf") as doc:
        assert doc.page_count == 4
        shared, formats, first, second = (str(page.get_text()).replace(" ", "") for page in doc)
        assert "120日" in shared and "资格" in shared and "评分" in shared
        assert "第六章" in formats and "投标函" in formats and "承诺书" in formats
        assert "488万元" in first and "700W" in first
        assert "165万元" in second and "备用电池" in second
        assert "165万元" not in first and "488万元" not in second
        assert "700W" not in second and "备用电池" not in first
        # 第四页第 3 行和第 4 行不相交，以预标位置独立检查定位。
        assert 0.25 < doc[3].search_for("165")[0].y0 / doc[3].rect.height < 0.36
        assert 0.37 < doc[3].search_for("备用电池")[0].y0 / doc[3].rect.height < 0.46


def test_addendum_replay_uses_identical_bytes() -> None:
    original = packages()
    delta = addendum()
    assert delta.body == addendum().body != original.body
    with OPEN(stream=delta.body, filetype="pdf") as doc:
        assert doc.page_count == 1
        text = str(doc[0].get_text()).replace(" ", "")
        assert "2026-12-15" in text and "2026-11-30" not in text
        assert "备用电池" not in text


def test_docx_page_break_and_unique_paragraph() -> None:
    with ZipFile(BytesIO(word().body)) as archive:
        assert archive.testzip() is None
        root = ElementTree.fromstring(archive.read("word/document.xml"))
        assert len(root.findall(".//{*}br")) == 1
        lines = ["".join(node.itertext()) for node in root.findall(".//{*}p")]
        assert sum("投标有效期" in line for line in lines) == 1
        assert "投标有效期" in lines[-1]


def test_image_only_upload_needs_real_ocr() -> None:
    with OPEN(stream=raster().body, filetype="pdf") as doc:
        assert doc.page_count == 1
        assert not str(doc[0].get_text()).strip()
        assert len(doc[0].get_images()) == 1
