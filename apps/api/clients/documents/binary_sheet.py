# 读取单工作表 BIFF8 仅值模板。先核验复合容器和记录，再按行还原字符串。
# 数字直接从 BIFF 位字段转定点十进制，不用浮点累计金额，也不读取公式的缓存值。
import struct
from collections.abc import Iterator
from decimal import Decimal, localcontext
from importlib import import_module
from io import BytesIO, StringIO

from apps.api.domain.errors import BusinessError, Code

BOF = 0x0809
BOUNDSHEET = 0x0085
NUMBER = 0x0203
RK = 0x027E
MUL_RK = 0x00BD
FORMULA = {0x0006, 0x0206, 0x0406, 0x04BC, 0x0221}
# 票据不接受密码保护、VBA、对象、外部数据引用和链接。
UNSAFE = {0x002F, 0x00D3, 0x005D, 0x01B8, 0x01AE, 0x0023, 0x01B5, 0x0018}
MAX_CELLS = 200000
MAX_COLUMNS = 64
MAX_ROWS = 65536
type Numbers = dict[tuple[int, int], str]


def _decimal(bits: int) -> Decimal:
    exponent = (bits >> 52) & 0x7FF
    fraction = bits & ((1 << 52) - 1)
    if not exponent and not fraction:
        return Decimal(0)
    if exponent == 0x7FF:
        raise BusinessError(Code.BAD)
    # 用相邻可表示值的中点确定能保留原始数值的最短十进制，避免引入二进制尾差。
    with localcontext() as context:
        context.prec = 1120
        coefficient = fraction + ((1 << 52) if exponent else 0)
        step = Decimal(2) ** (max(exponent, 1) - 1075)
        number = coefficient * step
        lower = step / (4 if exponent > 1 and not fraction else 2)
        upper = step / 2
        sign = -1 if bits >> 63 else 1
        for digits in range(1, 18):
            candidate = number.quantize(Decimal(1).scaleb(number.adjusted() + 1 - digits))
            delta = candidate - number
            if -lower < delta < upper or (coefficient % 2 == 0 and delta in {-lower, upper}):
                return candidate * sign
    raise BusinessError(Code.BAD)


def _rk(raw: bytes) -> Decimal:
    packed = int.from_bytes(raw, "little")
    if packed & 2:
        value = Decimal(int.from_bytes(raw, "little", signed=True) >> 2)
    else:
        value = _decimal((packed & ~3) << 32)
    return value / 100 if packed & 1 else value


def _records(data: bytes) -> Iterator[tuple[int, bytes]]:
    offset = 0
    while offset + 4 <= len(data):
        code, size = struct.unpack_from("<HH", data, offset)
        if not code and not size:
            if any(data[offset:]):
                raise BusinessError(Code.FORMAT)
            return
        offset += 4
        if offset + size > len(data) or code in UNSAFE:
            raise BusinessError(Code.FORMAT)
        if code in FORMULA:
            raise BusinessError(Code.BAD)
        yield code, data[offset : offset + size]
        offset += size


def _numeric(code: int, body: bytes, values: Numbers) -> None:
    row, col = struct.unpack_from("<HH", body)
    if code == NUMBER and len(body) == 14:
        values[row, col] = format(_decimal(int.from_bytes(body[6:], "little")), "f")
    elif code == RK and len(body) == 10:
        values[row, col] = format(_rk(body[6:]), "f")
    elif code == MUL_RK and (len(body) - 6) % 6 == 0:
        for offset in range(4, len(body) - 2, 6):
            values[row, col] = format(_rk(body[offset + 2 : offset + 6]), "f")
            col += 1
        if col - 1 != int.from_bytes(body[-2:], "little"):
            raise BusinessError(Code.FORMAT)
    else:
        raise BusinessError(Code.FORMAT)


def _inspect(content: bytes) -> Numbers:
    with import_module("olefile").OleFileIO(BytesIO(content)) as container:
        paths = container.listdir()
        if ["Workbook"] not in paths or any(
            len(p) != 1
            or p[0] not in {"Workbook", "\x05SummaryInformation", "\x05DocumentSummaryInformation"}
            for p in paths
        ):
            raise BusinessError(Code.FORMAT)
        raw = container.openstream("Workbook").read()
    sheets = 0
    numbers: Numbers = {}
    for code, body in _records(raw):
        if code == BOF and struct.unpack_from("<HH", body) not in {(0x0600, 5), (0x0600, 16)}:
            raise BusinessError(Code.FORMAT)
        if code == BOUNDSHEET:
            if body[4:6] != b"\x00\x00":
                raise BusinessError(Code.FORMAT)
            sheets += 1
        if code in {RK, MUL_RK, NUMBER}:
            _numeric(code, body, numbers)
        if len(numbers) > MAX_CELLS:
            raise BusinessError(Code.SIZE)
    if sheets != 1:
        raise BusinessError(Code.FORMAT)
    return numbers


def _value(kind: int, value: object, position: tuple[int, int], numbers: Numbers) -> str:
    if kind in {0, 6}:
        return ""
    if kind == 1 and isinstance(value, str):
        return value
    if kind == 2 and position in numbers:
        return numbers[position]
    raise BusinessError(Code.BAD)


def read_binary(content: bytes) -> tuple[tuple[str, ...], ...]:
    """输入受限 XLS 字节，返回原行序的值。活动内容、日期、错误单元格或超限拒绝。"""
    numbers = _inspect(content)
    book = import_module("xlrd").open_workbook(
        file_contents=content, logfile=StringIO(), on_demand=True, ragged_rows=True
    )
    try:
        sheet = book.sheet_by_index(0)
        if sheet.nrows > MAX_ROWS or sheet.ncols > MAX_COLUMNS:
            raise BusinessError(Code.SIZE)
        rows = []
        count = 0
        for row in range(sheet.nrows):
            count += sheet.row_len(row)
            if count > MAX_CELLS:
                raise BusinessError(Code.SIZE)
            rows.append(
                tuple(
                    _value(cell.ctype, cell.value, (row, col), numbers)
                    for col, cell in enumerate(sheet.row(row))
                )
            )
        return tuple(rows)
    finally:
        book.release_resources()
