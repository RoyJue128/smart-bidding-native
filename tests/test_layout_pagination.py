# 在实际无网 Office 里检查可容纳的报价行整行换页及超高行自然续排。
# 只使用合成数据，正文按绘制顺序核对，不按坐标重排文字。
from collections.abc import Callable, Sequence

import pymupdf

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.domain.layouts import Assembly, LayoutConfig, Segment

_OPEN: Callable[..., pymupdf.Document] = pymupdf.open
_CONFIG = LayoutConfig("2.20", "宋体", "1.25", True)


def _render(rows: Sequence[tuple[str, ...]]) -> tuple[bytes, bool]:
    cells = tuple(
        Segment("details", "cell", i, j, value)
        for i, row in enumerate(rows, 1)
        for j, value in enumerate(row, 1)
    )
    segments = (
        Segment("details", "heading", 0, 0, "分项报价表"),
        *cells,
        Segment("end", "heading", 0, 0, "后续章节"),
        Segment("end", "paragraph", 1, 0, "合成结束段"),
    )
    source = Assembly("排版验证", "T01", "测试包", _CONFIG, segments, ())
    renderer = LocalRenderer()
    word = renderer.assemble(source)
    pdf = renderer.render(word)
    result = renderer.inspect(word, pdf)
    assert result.segments == source.segments and result.config == _CONFIG
    assert {"toc", "pagination", "watermark"} <= set(result.checks)
    return pdf, {"templates", "amounts", "pdfText"} <= set(result.checks)


def test_fitting_price_rows_move_as_a_unit() -> None:
    rows = [
        (f"甲{i:02d}" + "合成设备名称" * 7 + f"乙{i:02d}", "1.00", "2.3400", "2.34", f"丙{i:02d}")
        for i in range(12)
    ]
    pdf, passed = _render(rows)
    with _OPEN(stream=pdf, filetype="pdf") as doc:
        pages = ["".join(page.get_text("text", sort=False).split()) for page in doc]
    assert len(pages) > 4
    for row in rows:
        token = "".join(row)
        assert sum(token in page for page in pages) == 1
    assert passed


def test_overheight_row_keeps_all_text() -> None:
    value = "同一格连续内容" * 350
    pdf, passed = _render([(value,)])
    with _OPEN(stream=pdf, filetype="pdf") as doc:
        assert len(doc) > 4
    assert passed
