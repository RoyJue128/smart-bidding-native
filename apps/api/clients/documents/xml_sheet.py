# 对单表 XLSX 只读取显式值和共享字符串。保留 XML 十进制原值与稀疏行列编号。
# 不展开到磁盘，不计算公式，也不访问外部关系、嵌入对象或活动内容。
import re
from importlib import import_module
from io import BytesIO
from xml.etree.ElementTree import Element
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from apps.api.domain.errors import BusinessError, Code

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
MAX_ENTRIES = 1000
MAX_EXPANDED = 80 * 1024 * 1024
MAX_PART = 24 * 1024 * 1024
MAX_ROWS = 65536
MAX_COLUMNS = 64
MAX_VALUES = 200000
CELL = re.compile(r"([A-Z]{1,2})([1-9][0-9]{0,4})")
SHEET = re.compile(r"xl/worksheets/sheet[1-9][0-9]*\.xml")
UNSAFE = (
    "xl/externallinks/",
    "xl/embeddings/",
    "xl/activex/",
    "xl/macrosheets/",
    "xl/connections.",
    "xl/querytables/",
    "xl/dialogsheets/",
    "xl/vba",
)


def _xml(package: ZipFile, name: str) -> Element:
    root: Element = import_module("defusedxml.ElementTree").fromstring(
        package.read(name), forbid_dtd=True
    )
    return root


def _members(package: ZipFile) -> str:
    files = package.infolist()
    if len(files) > MAX_ENTRIES or sum(f.file_size for f in files) > MAX_EXPANDED:
        raise BusinessError(Code.SIZE)
    seen: set[str] = set()
    for entry in files:
        name = entry.filename.casefold()
        if entry.file_size > MAX_PART:
            raise BusinessError(Code.SIZE)
        if (
            name in seen
            or name.startswith(("/", *UNSAFE))
            or name.endswith(".bin")
            or entry.flag_bits & 1
            or entry.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
            or ".." in name.split("/")
            or "\\" in name
            or ":" in name
        ):
            raise BusinessError(Code.FORMAT)
        seen.add(name)
        if name.endswith(".rels"):
            _relations(_xml(package, entry.filename))
    sheets = [entry.filename for entry in files if SHEET.fullmatch(entry.filename)]
    if len(sheets) != 1:
        raise BusinessError(Code.FORMAT)
    return sheets[0]


def _relations(links: Element) -> None:
    for link in links:
        target = link.get("Target", "")
        if (
            link.get("TargetMode", "Internal") != "Internal"
            or target.startswith(("//", "\\"))
            or ":" in target
            or link.get("Type", "").endswith(("/hyperlink", "/externalLink"))
        ):
            raise BusinessError(Code.FORMAT)


def _workbook(package: ZipFile, sheet: str) -> None:
    manifest = _xml(package, "[Content_Types].xml")
    if not any(
        entry.get("PartName") == "/xl/workbook.xml"
        and entry.get("ContentType")
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
        for entry in manifest
    ):
        raise BusinessError(Code.FORMAT)
    book = _xml(package, "xl/workbook.xml")
    sheets = book.findall(f"{NS}sheets/{NS}sheet")
    if len(sheets) != 1 or sheets[0].get("state", "visible") != "visible":
        raise BusinessError(Code.FORMAT)
    links = _xml(package, "xl/_rels/workbook.xml.rels")
    bound = [
        link.get("Target", "")
        for link in links
        if link.get("Id") == sheets[0].get(RID) and link.get("Type", "").endswith("/worksheet")
    ]
    if len(bound) != 1 or bound[0] not in {"/" + sheet, sheet.removeprefix("xl/")}:
        raise BusinessError(Code.FORMAT)


def _string(element: Element) -> str:
    return "".join(node.text or "" for node in element.iter(NS + "t"))


def _value(cell: Element, strings: list[str]) -> str:
    if cell.find(NS + "f") is not None:
        raise BusinessError(Code.BAD)
    kind = cell.get("t", "n")
    value = cell.findtext(NS + "v", "")
    if kind == "inlineStr":
        return _string(cell)
    if kind == "s" and value.isdecimal() and int(value) < len(strings):
        return strings[int(value)]
    if kind == "n" and (
        not value or re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value)
    ):
        return value
    raise BusinessError(Code.BAD)


def _row(row: Element, index: int, strings: list[str]) -> tuple[str, ...]:
    values: list[str] = []
    for cell in row.findall(NS + "c"):
        address = CELL.fullmatch(cell.get("r", ""))
        if not address or int(address[2]) != index:
            raise BusinessError(Code.BAD)
        col = 0
        for letter in address[1]:
            col = col * 26 + ord(letter) - ord("A") + 1
        if col <= len(values) or col > MAX_COLUMNS:
            raise BusinessError(Code.BAD)
        values.extend([""] * (col - 1 - len(values)))
        values.append(_value(cell, strings))
    return tuple(values)


def read_xml(content: bytes) -> tuple[tuple[str, ...], ...]:
    """输入单个 XLSX 文件，返回按原始行号排列的值。异常结构、非值或超限拒绝。"""
    with ZipFile(BytesIO(content)) as package:
        path = _members(package)
        _workbook(package, path)
        strings = []
        if "xl/sharedStrings.xml" in package.namelist():
            strings = [
                _string(item) for item in _xml(package, "xl/sharedStrings.xml").findall(NS + "si")
            ]
        source = _xml(package, path)
    if len(strings) > MAX_VALUES or source.tag != NS + "worksheet":
        raise BusinessError(Code.FORMAT)
    rows: list[tuple[str, ...]] = []
    used = 0
    for row in source.findall(f"{NS}sheetData/{NS}row"):
        index = int(row.get("r", "0"))
        if index <= len(rows) or index > MAX_ROWS:
            raise BusinessError(Code.BAD)
        values = _row(row, index, strings)
        used += len(values)
        if used > MAX_VALUES:
            raise BusinessError(Code.SIZE)
        rows.extend([()] * (index - len(rows) - 1))
        rows.append(values)
    return tuple(rows)
