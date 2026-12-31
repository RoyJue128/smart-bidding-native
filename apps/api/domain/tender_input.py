# 核验项目金额、文档锚点、OCR 分数及标包作用域。只处理本次解析的不可变数据。
# 不把布尔值或字符串隐式转换成坐标，不把不确定页改为第一页。
import re
from decimal import Decimal
from math import isfinite

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Line, Package, Split

MAX_LINES = 50000
MAX_PAGES = 2000


def amount(value: str | None) -> str | None:
    """输入万元定点字符串，返回两位小数或空，精度或金额非法抛 BAD。"""
    if value is None:
        return None
    if (
        not re.fullmatch(r"(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?", value, re.ASCII)
        or Decimal(value) <= 0
    ):
        raise BusinessError(Code.BAD)
    return format(Decimal(value), ".2f")


def ocr_score(raw: str | None) -> Decimal | None:
    """将 0 到 1 的 OCR 分数换算为百分数，缺失保留未知，格式错误抛 BAD。"""
    if raw is None:
        return None
    if not re.fullmatch(r"(?:0(?:\.\d{1,24})?|1(?:\.0{1,24})?)", raw, re.ASCII):
        raise BusinessError(Code.BAD)
    return Decimal(raw) * 100


def _location(line: Line, pages: int) -> None:
    if line.page is not None and (type(line.page) is not int or not 1 <= line.page <= pages):
        raise BusinessError(Code.BAD)
    if line.page is None or line.bbox is None:
        if not line.uncertain:
            raise BusinessError(Code.BAD)
        return
    if (
        type(line.bbox) is not tuple
        or len(line.bbox) != 4
        or not all(type(n) in (int, float) and isfinite(n) and 0 <= n <= 1 for n in line.bbox)
    ):
        raise BusinessError(Code.BAD)
    x0, y0, x1, y1 = line.bbox
    if x0 >= x1 or y0 >= y1:
        raise BusinessError(Code.BAD)


def _shape(split: Split) -> None:
    if type(split) is not Split or type(split.pages) is not int:
        raise BusinessError(Code.BAD)
    if type(split.lines) is not tuple or type(split.packages) is not tuple:
        raise BusinessError(Code.BAD)
    for item in split.packages:
        if (
            type(item) is not Package
            or type(item.ref) is not str
            or type(item.name) is not str
            or not item.name.strip()
        ):
            raise BusinessError(Code.BAD)
    for line in split.lines:
        if (
            type(line) is not Line
            or type(line.uncertain) is not bool
            or type(line.is_table) is not bool
        ):
            raise BusinessError(Code.BAD)
        strings = (
            line.ref,
            line.text,
            line.chapter,
            line.number,
            line.package,
            line.template,
            line.target,
            line.action,
            line.node,
        )
        if not all(type(s) is str for s in strings) or type(line.fields) is not tuple:
            raise BusinessError(Code.BAD)
        if not all(type(s) is str for s in line.fields) or (
            line.confidence is not None and type(line.confidence) is not str
        ):
            raise BusinessError(Code.BAD)


def validated(split: Split) -> Split:
    """输入适配器结果，返回边界明确的可用解析。越界、重复或未声明分包抛 BAD。"""
    _shape(split)
    refs = {item.ref for item in split.packages}
    if not 1 <= split.pages <= MAX_PAGES or not 1 <= len(split.lines) <= MAX_LINES:
        raise BusinessError(Code.BAD)
    if not refs or len(refs) != len(split.packages) or any(not ref.strip() for ref in refs):
        raise BusinessError(Code.BAD)
    if "all" in refs and len(refs) != 1:
        raise BusinessError(Code.BAD)
    scopes = refs | {""}
    seen: set[str] = set()
    for line in split.lines:
        if not re.fullmatch("[1-9][0-9]{0,8}", line.ref) or line.ref in seen:
            raise BusinessError(Code.BAD)
        if not line.text.strip() or "\x00" in line.text or line.package not in scopes:
            raise BusinessError(Code.BAD)
        _location(line, split.pages)
        ocr_score(line.confidence)
        seen.add(line.ref)
    return split


def choose(split: Split, package: str) -> tuple[Line, ...]:
    """按唯一已选标包返回本包和公共段。未选或未找到该包抛 TENDER。"""
    if not package or package not in {p.ref for p in split.packages}:
        raise BusinessError(Code.TENDER)
    return tuple(line for line in split.lines if line.package in ("", package))
