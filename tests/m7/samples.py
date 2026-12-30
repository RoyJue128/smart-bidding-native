"""从脱敏条款、报价和技术参数制作可上传文件，禁止引入原始客户材料。
短版用于交互，重分页版用于计时，均在新建的本机临时目录内使用。
"""

import csv
from pathlib import Path

from tests.m2.materials import FONT, MARGIN, PDF, PITCH, TOP, Upload
from tests.m3.materials import OPEN, _term
from tests.m4.materials import HEADERS, quote_rows
from tests.m4.prices import TEST_PARAMETERS
from tests.m5.materials import source
from tests.test_tender_documents import _main_pdf

REFERENCE_PAGES = 144
FORM_PAGE = 3
FORM_LINE = 7


def tender() -> Upload:
    """补入主样本表 5.1 与两条红线的关联，原引用丢失或越界时拒绝出件。"""
    cross = _term(311, "表5.1") + " " + _term(311, "关键商务和技术指标响应偏差表")
    line = cross + " 逐条响应" + _term(311, "*1") + "与" + _term(311, "*3")
    with OPEN(stream=source().body, filetype="pdf") as doc:
        page = doc[FORM_PAGE]
        assert len(doc) == 6 and TOP + PITCH * FORM_LINE < page.rect.height
        page.insert_text((MARGIN, TOP + PITCH * FORM_LINE), line, fontsize=FONT, fontname="china-s")
        return Upload("tender.pdf", PDF, bytes(doc.tobytes(no_new_id=True)))


def _csv(path: Path, rows: tuple[tuple[str, ...], ...]) -> None:
    # 样本虽已脱敏，仍不允许生成可被表格软件解释为公式的单元格。
    if any(v.lstrip().startswith(("=", "+", "-", "@")) for row in rows for v in row):
        raise ValueError("请先检查样本中的表格字段")
    with path.open("x", encoding="utf-8", newline="") as output:
        csv.writer(output).writerows(rows)


def export_inputs(directory: Path) -> None:
    """仅在全新目录写入四个受控文件。目标已存在或输入错误时直接失败。"""
    directory.mkdir(mode=0o700)
    (directory / "tender.pdf").write_bytes(tender().body)
    (directory / "reference-144.pdf").write_bytes(_main_pdf())
    _csv(directory / "prices.csv", (HEADERS, *quote_rows()))
    _csv(directory / "parameters.csv", (("key", "value"), *TEST_PARAMETERS))
