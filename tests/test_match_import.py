# 使用合成表格验证离线数据取值与定点精度，不调用外部工具或读取客户文件。
# 行级业务校验及人工确认由报价服务测试覆盖。
from decimal import Decimal
from importlib import import_module
from io import BytesIO
from zipfile import ZipFile

import pytest

from apps.api.clients.documents.import_sheet import (
    CSV,
    MAX_BYTES,
    XLS,
    XLSX,
    LocalSheets,
    read_rows,
)
from apps.api.domain.errors import BusinessError
from apps.api.domain.matches import Offer, Price
from apps.api.repositories.pricing import amounts


def test_csv_raw_decimal() -> None:
    content = "名称,单价\n材料,9999999999.1234".encode("utf-8-sig")
    assert read_rows(content, "text/csv")[1][1] == "9999999999.1234"


def test_empty_sheet() -> None:
    with pytest.raises(BusinessError):
        read_rows(b"", "text/csv")


def _xls(*, formula: bool = False) -> bytes:
    writer = import_module("xlwt")
    book = writer.Workbook()
    sheet = book.add_sheet("报价")
    for col, header in enumerate(("itemName", "qty", "unitPriceWan", "role")):
        sheet.write(0, col, header)
    sheet.write(2, 0, "项目")
    sheet.write(2, 1, 5)
    sheet.write(2, 2, writer.Formula("B3*2") if formula else Decimal("52.44"))
    sheet.write(2, 3, "whole")
    sheet.write(3, 0, "配件")
    sheet.write(3, 1, Decimal("1.25"))
    sheet.write(3, 2, Decimal("9999999999.1234"))
    sheet.write(3, 3, "part")
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def _xlsx(*, formula: bool = False, external: bool = False) -> bytes:
    stream = BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rels = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with ZipFile(stream, "w") as file:
        file.writestr(
            "[Content_Types].xml",
            f'<Types><Override PartName="/xl/workbook.xml" ContentType="{XLSX}.main+xml"/></Types>',
        )
        file.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{ns}" xmlns:r="{rels}">'
            '<sheets><sheet name="Test" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        file.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships><Relationship Id="rId1" '
            f'Type="{rels}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        file.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}"><si><t>key</t></si></sst>')
        expression = "<f>1+1</f>" if formula else ""
        file.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{ns}"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c>'
            '<c r="B1" t="inlineStr"><is><t>value</t></is></c></row>'
            f'<row r="3"><c r="B3">{expression}<v>1.2300</v></c></row></sheetData></worksheet>',
        )
        if external:
            file.writestr(
                "xl/worksheets/_rels/sheet1.xml.rels",
                "<Relationships>"
                '<Relationship TargetMode="External" Target="outside"/></Relationships>',
            )
    return stream.getvalue()


def test_sheet_values() -> None:
    sheets = LocalSheets()
    assert sheets.read(_xlsx(), XLSX) == (("key", "value"), (), ("", "1.2300"))
    assert sheets.read(_xls(), XLS) == (
        ("itemName", "qty", "unitPriceWan", "role"),
        (),
        ("项目", "5", "52.44", "whole"),
        ("配件", "1.25", "9999999999.1234", "part"),
    )
    assert sheets.read(b'key,value\r\n\r\nx,"1,2"', CSV) == (("key", "value"), (), ("x", "1,2"))


def test_reject_content() -> None:
    for data, mime in (
        (_xlsx(formula=True), XLSX),
        (_xlsx(external=True), XLSX),
        (_xls(formula=True), XLS),
        (_xls(), CSV),
        (_xlsx(), XLS),
        (b"key,value\nx, =1+1", CSV),
        (b"key,value\nx,\xff", CSV),
    ):
        with pytest.raises(BusinessError):
            LocalSheets().read(data, mime)
    with pytest.raises(BusinessError, match="FILE_TOO_LARGE"):
        LocalSheets().read(b"x" * (MAX_BYTES + 1), CSV)


def test_rounding_and_precision() -> None:
    rows = (Price("整机", "1.00", "1.0050", "whole"), Price("配件", "2", "0.0025", "part"))
    with pytest.raises(BusinessError):
        amounts(Offer(rows))
    money = amounts(Offer(rows, rounding_accepted=True))
    assert money.subtotals == (Decimal("1.01"), Decimal("0.01"))
    assert money.parts == Decimal("0.01") and money.total == Decimal("1.01")
    for qty, unit in (
        ("0", "1"),
        ("1.001", "1"),
        ("1", "1.00001"),
        ("10000000000", "1"),
        ("1", "10000000000"),
        ("9999999999.99", "9999999999.9999"),
    ):
        with pytest.raises(BusinessError):
            amounts(Offer((Price("合成", qty, unit),), rounding_accepted=True))
