"""在内存生成 BIFF8 报价表、单工作表参数和临界 CSV，走正式预检。
只使用合成文件，解析器上限与业务行校验分开核实。
"""

from decimal import Decimal
from importlib import import_module
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZipFile

from apps.api.clients.documents.import_sheet import LocalSheets
from tests.m2.limits import TIMEOUT
from tests.m2.materials import Upload
from tests.m2.service import Group
from tests.m2.wire import denied, read
from tests.m3.wire import route
from tests.m4.materials import HEADERS, quote_rows
from tests.m4.prices import PRECHECK, TEST_PARAMETERS, _import, save, verify_totals
from tests.m4.wire import Match, Preview, fetch
from tests.test_match_import import _xlsx

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
LIMIT = 20_971_520
ROW_BYTES = 20_480


def _prices() -> Upload:
    book = import_module("xlwt").Workbook()
    sheet = book.add_sheet("报价")
    for column, header in enumerate(HEADERS):
        sheet.write(0, column, header)
    for index, (name, qty, price, role) in enumerate(quote_rows(), 1):
        sheet.write(index, 0, name)
        sheet.write(index, 1, Decimal(qty))
        sheet.write(index, 2, Decimal(price))
        sheet.write(index, 3, role)
    stream = BytesIO()
    book.save(stream)
    return Upload("prices.xls", "application/vnd.ms-excel", stream.getvalue())


def _parameters() -> Upload:
    # 沿用单表工作簿的关系和内容类型，只替换工作表行。
    stream = BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    content = [f'<worksheet xmlns="{ns}"><sheetData>']
    for index, (key, value) in enumerate((("key", "value"), *TEST_PARAMETERS), 1):
        content.append(
            f'<row r="{index}"><c r="A{index}" t="inlineStr"><is><t>{key}</t></is></c>'
            f'<c r="B{index}" t="inlineStr"><is><t>{escape(value)}</t></is></c></row>'
        )
    content.append("</sheetData></worksheet>")
    with ZipFile(BytesIO(_xlsx())) as original, ZipFile(stream, "w") as output:
        for name in original.namelist():
            if name == "xl/worksheets/sheet1.xml":
                output.writestr(name, "".join(content))
            else:
                output.writestr(name, original.read(name))
    return Upload("params.xlsx", XLSX, stream.getvalue())


def _limit(group: Group, item: Match) -> None:
    # 每个单元格小于 32767 字符。精确上限按解码字节通过解析，超限走实际 HTTP 拒绝。
    data = (b"x" * (ROW_BYTES - 1) + b"\n") * (LIMIT // ROW_BYTES)
    assert len(data) == LIMIT
    assert len(LocalSheets().read(data, "text/csv")) == LIMIT // ROW_BYTES
    oversized = Upload("limit.csv", "text/csv", data + b"x")
    reply = group.first.post(route(item, PRECHECK), json=_import(item, oversized), timeout=TIMEOUT)
    denied(reply, 413, "FILE_TOO_LARGE")
    assert fetch(group.peer, item) == item


def spreadsheets(group: Group, item: Match) -> Match:
    """在空项目先后预检并确认两种工作簿，核对第二份参数不覆盖已保存报价。"""
    _limit(group, item)
    for kind, file in (("prices", _prices()), ("parameters", _parameters())):
        body = _import(item, file, kind)
        result = read(group.first.post(route(item, PRECHECK), json=body), Preview)
        assert result.revision == item.revision and result.ruleVersion == item.ruleVersion
        assert fetch(group.peer, item) == item
        if kind == "parameters":
            assert result.offer.rows == item.offer.rows
            assert {p.key: p.value for p in result.offer.parameters} == dict(TEST_PARAMETERS)
        else:
            assert result.offer.parameters == []
        item = save(
            group.first, item, {**result.offer.model_dump(), "previewHash": result.previewHash}
        )
        assert item.offer == result.offer
        verify_totals(item)
    return item
