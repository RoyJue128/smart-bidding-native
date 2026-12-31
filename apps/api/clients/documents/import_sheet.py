# 隔离报价表格的文件格式、行号和原始值，保留表头及中间空行交由业务校验。
# 不提交数据，不执行公式、宏或链接，不在此计算任何报价。
import csv
from io import StringIO

from apps.api.clients.documents.binary_sheet import read_binary
from apps.api.clients.documents.xml_sheet import read_xml
from apps.api.domain.errors import BusinessError, Code

CSV = "text/csv"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
XLS = "application/vnd.ms-excel"
MAX_BYTES = 20971520
MAX_CELLS = 200000
MAX_ROWS = 65536
MAX_COLUMNS = 64
MAX_TEXT = 32767
type Rows = tuple[tuple[str, ...], ...]


def _csv(content: bytes) -> Rows:
    text = content.decode("utf-8-sig")
    if "\x00" in text:
        raise BusinessError(Code.FORMAT)
    result: list[tuple[str, ...]] = []
    size = 0
    for row in csv.reader(StringIO(text, newline=""), strict=True):
        size += len(row)
        if len(row) > MAX_COLUMNS or len(result) >= MAX_ROWS or size > MAX_CELLS:
            raise BusinessError(Code.SIZE)
        result.append(tuple(row))
    return tuple(result)


def _read(content: bytes, mime: str) -> Rows:
    if mime == XLSX and content.startswith(b"PK\x03\x04"):
        return read_xml(content)
    if mime == XLS and content.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        return read_binary(content)
    if mime == CSV and not content.startswith((b"PK\x03\x04", bytes.fromhex("d0cf11e0a1b11ae1"))):
        return _csv(content)
    raise BusinessError(Code.FORMAT)


def read_rows(content: bytes, mime: str) -> Rows:
    """输入内存文件和 MIME，返回原始行值。格式错误、超限或非值单元格分别拒绝。"""
    if not content:
        raise BusinessError(Code.FORMAT)
    if len(content) > MAX_BYTES:
        raise BusinessError(Code.SIZE)
    try:
        rows = _read(content, mime)
    except BusinessError:
        raise
    except Exception:
        # 解析库异常可能包含路径、行值或 XML 片段。
        raise BusinessError(Code.FORMAT) from None
    if not rows or not rows[0]:
        raise BusinessError(Code.BAD)
    if sum(map(len, rows)) > MAX_CELLS:
        raise BusinessError(Code.SIZE)
    for row in rows:
        for value in row:
            if len(value) > MAX_TEXT or "\x00" in value or value.lstrip().startswith(("=", "@")):
                raise BusinessError(Code.BAD)
    return rows


class LocalSheets:
    def read(self, content: bytes, mime: str) -> Rows:
        """按上传字节与标准 MIME 读取单表，保留首行。仅返回值，非法输入抛业务异常。"""
        return read_rows(content, mime)
