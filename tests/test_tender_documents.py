# 合成 PDF 和 DOCX 验证定位歧义、包作用域和补遗目标。真实解析独立运行。
# 只读取已批准的脱敏样本，正文不进入检查输出或日志。
import json
import time
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pymupdf
import pytest

from apps.api.clients.documents.parse import WORD, LocalDocuments
from apps.api.clients.documents.split import LocalTenders, _split
from apps.api.clients.documents.templates import template
from apps.api.domain.errors import BusinessError
from apps.api.domain.tenders import Split
from scripts.dev.check_documents import _scan, _word

PDF = "application/pdf"
SAMPLE = Path("sample_data/tender_sample_02_uav_grid_desensitized.md")
_OPEN: Callable[[], pymupdf.Document] = pymupdf.open
_PAGES = 144


def _rows(*lines: str) -> Split:
    body = [[text, 1, [0.05, 0.2, 0.8, 0.3], "1", False, "", False] for text in lines]
    return _split(json.dumps([1, body]).encode())


@pytest.mark.parametrize("mime", ["text/plain", "image/png", "application/pdf"])
def test_reject_bad_source(mime: str) -> None:
    with pytest.raises(BusinessError):
        LocalTenders().split(b"invalid", mime)


@pytest.mark.parametrize("score", ["-0.1", "1.1", "85", "NaN", ""])
def test_ocr_scale(score: str) -> None:
    with pytest.raises(BusinessError):
        _split(json.dumps([1, [["测试", 1, [0, 0, 1, 1], score, False, "", False]]]).encode())


@pytest.mark.parametrize(
    "page,box", [(2, (0, 0, 1, 1)), (0, (0, 0, 1, 1)), (1, (0, 1, 1, 0)), (1, (0.2, 0.1, 1.1, 0.2))]
)
def test_invalid_position(page: int, box: tuple[float, ...]) -> None:
    with pytest.raises(BusinessError):
        _split(json.dumps([1, [["测试", page, box, "1", False, "", False]]]).encode())


def test_scope() -> None:
    result = _rows("第一章 通用", "标包 1", "1.1 材料", "第二包", "2.5 参数", "公共条款", "附录")
    assert [p.ref for p in result.packages] == ["1", "2"]
    assert [line.package for line in result.lines] == ["", "1", "1", "2", "2", "", ""]
    assert result.lines[4].number == "2.5"
    assert _rows("第一章 公告").packages[0].ref == "all"


@pytest.mark.parametrize(
    "text,action,target",
    [
        ("删除第2.5条", "delete", "2.5"),
        ("第3.1条修改为材料", "replace", "3.1"),
        ("新增第1.3条", "add", "1.3"),
        ("第2.5条及第2.6条修改为另行核对", "replace", ""),
        ("修改为最新批次", "replace", ""),
        ("第六章 投标文件格式", "", ""),
    ],
)
def test_targets(text: str, action: str, target: str) -> None:
    line = _rows(text).lines[0]
    assert (line.action, line.target) == (action, target)


def test_official_slots() -> None:
    title = "一、投标函【投标人】{金额}【投标人】"
    assert template("第五章", title) == ("", ())
    assert template("第六章", title) == ("投标函", ("投标人", "金额"))
    assert not template("第六章", "按要求填写投标函，不得修改")[0]


def test_template_boundary() -> None:
    parts = _rows(
        "第六章 格式",
        "一、投标函",
        "【姓名】",
        "二、分项报价表",
        "金额：____",
        "标包 2",
        "【备注】",
    )
    assert parts.lines[1].fields == ("姓名",)
    assert parts.lines[3].fields == ("金额",)


def test_numbered_change() -> None:
    assert _rows("2.5 修改为新值").lines[0].target == "2.5"
    assert _rows("标包一", "通用性能要求").lines[-1].package == "1"


def _mixed() -> bytes:
    with _OPEN() as doc:
        page = doc.new_page()
        for index, text in enumerate(
            (
                "第一章 公共条款",
                "标包 1",
                "1.1 技术条件",
                "标包 2",
                "2.5 ★最高投标限价 165 万元",
                "第六章 投标文件格式",
                "一、投标函【单位】",
            )
        ):
            page.insert_text((40, 50 + index * 30), text, fontname="china-s")
        for x in (50, 150, 250):
            page.draw_line((x, 300), (x, 400))
        for y in (300, 350, 400):
            page.draw_line((50, y), (250, y))
        for point, value in [
            ((55, 320), "型号"),
            ((160, 320), "参数"),
            ((55, 372), "A1"),
            ((160, 372), "100W"),
        ]:
            page.insert_text(point, value, fontname="china-s")
        second = doc.new_page()
        second.insert_image(second.rect, stream=_scan())
        return bytes(doc.tobytes())


def _structured_word() -> bytes:
    data = BytesIO()
    duplicate = "<w:p><w:r><w:t>同名段落</w:t></w:r></w:p>"
    with ZipFile(BytesIO(_word())) as source, ZipFile(data, "w") as dest:
        for name in source.namelist():
            content = source.read(name)
            if name == "word/document.xml":
                table = (
                    "<w:tbl><w:tblGrid><w:gridCol w:w='8200'/></w:tblGrid><w:tr>"
                    "<w:tc><w:p><w:r><w:t>唯一表格</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
                )
                content = content.replace(
                    b"</w:body>", (duplicate * 2 + table + "</w:body>").encode()
                )
            dest.writestr(name, content)
    return data.getvalue()


def _place(page: pymupdf.Page, lines: list[str]) -> None:
    y = 50
    for line in lines:
        for start in range(0, len(line), 46):
            page.insert_text((36, y), line[start : start + 46], fontname="china-s", fontsize=10)
            y += 16


def _main_pdf() -> bytes:
    # 主样本同源重分页。只做定位冒烟，不推断原招标文件页面或目标服务器容量。
    lines = [line for line in SAMPLE.read_text().splitlines() if line.strip()]
    with _OPEN() as doc:
        for i in range(_PAGES):
            _place(doc.new_page(), lines[len(lines) * i // _PAGES : len(lines) * (i + 1) // _PAGES])
        return bytes(doc.tobytes())


def _check_word(splitter: LocalTenders) -> None:
    word = _structured_word()
    results = splitter.split(word, WORD)
    assert results.pages == 1 and len(results.lines) == 4
    assert all(line.node.startswith("/w:document/w:body/") for line in results.lines)
    assert results.lines[0].page == 1 and results.lines[0].bbox
    assert all(line.uncertain and line.page is None for line in results.lines[1:3])
    assert results.lines[-1].is_table and "w:tr[" in results.lines[-1].node
    assert results.lines[-1].bbox and results.lines[-1].page == 1
    assert LocalDocuments().preview(word, WORD, 1, "TEST-A") != LocalDocuments().preview(
        word, WORD, 1, "TEST-B"
    )
    print("DOCX unique anchors", 2, "ambiguous retained", 2, flush=True)


def run_tender_documents() -> None:
    """在本机派生镜像实测双包、表格、DOCX 及脱敏长文。失败抛断言或业务异常。"""
    splitter = LocalTenders()
    result = splitter.split(_mixed(), PDF)
    assert result.pages == 2 and [p.ref for p in result.packages] == ["1", "2"]
    assert sum(row.is_table for row in result.lines) == 2
    assert any(row.template and row.fields for row in result.lines)
    assert all(row.page and row.bbox and not row.uncertain for row in result.lines)
    scanned = [line for line in result.lines if line.page == 2]
    assert scanned and any(line.confidence != "1" for line in scanned)
    assert len({line.ref for line in result.lines}) == len(result.lines)
    print(
        "mixed pages",
        result.pages,
        "OCR rows",
        len(scanned),
        "packages",
        len(result.packages),
        flush=True,
    )
    _check_word(splitter)
    raw = _main_pdf()
    start = time.monotonic()
    long = splitter.split(raw, PDF)
    assert long.pages == _PAGES and {line.page for line in long.lines} == set(range(1, _PAGES + 1))
    assert all(line.bbox and not line.uncertain for line in long.lines)
    count = sum(bool(line.template) for line in long.lines)
    assert count > 0
    print(
        "sample pages",
        long.pages,
        "anchors",
        len(long.lines),
        "template headings",
        count,
        "elapsed_s",
        round(time.monotonic() - start, 3),
    )


if __name__ == "__main__":
    run_tender_documents()
