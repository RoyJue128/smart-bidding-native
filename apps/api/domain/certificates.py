# 规范企业资料分类字段、来源页与置信度。证书风险按业务日期逐日计算。
# 识别候选不等于人工确认，缺少字段必须由成员核对。
import re
from datetime import date

from apps.api.domain.contracts import PAGES, missing, percentage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry, FieldValue, Rules

CERTIFICATE = ("code", "issuer", "expires")
FIELDS = {
    "company": CERTIFICATE,
    "qualification": CERTIFICATE,
    "contract": ("code", *PAGES),
    "product": ("supplier", "model", "parameters"),
    "template": ("summary",),
}
THRESHOLD = 85
MAX_VALUE = 2000
MAX_PAGES = 2000


def expiry(raw: str, today: date, days: int) -> str:
    """按 ISO 日期、业务日期及预警天数返回状态，缺失或非法日期标未知。"""
    try:
        end = date.fromisoformat(raw)
    except ValueError:
        return "unknown"
    if end.isoformat() != raw:
        return "unknown"
    remaining = (end - today).days
    if remaining < 0:
        return "expired"
    return "expiring" if remaining <= days else "valid"


def low(confidence: str) -> bool:
    """输入百分数字符串，返回是否严格低于 85%，非法数字抛 BAD。"""
    return percentage(confidence) < THRESHOLD


def _names(category: str, pages: int) -> tuple[str, ...]:
    if category not in FIELDS or type(pages) is not int or not 1 <= pages <= MAX_PAGES:
        raise BusinessError(Code.BAD)
    return FIELDS[category]


def _value(raw: str) -> str:
    if not isinstance(raw, str) or len(raw) > MAX_VALUE or re.search(r"[\x00-\x08\x0b-\x1f]", raw):
        raise BusinessError(Code.BAD)
    return raw.strip()


def parsed_fields(
    category: str, fields: tuple[FieldValue, ...], pages: int
) -> tuple[FieldValue, ...]:
    """检查本地识别结果和页号，按分类补齐待复核字段。重复或未知字段抛 BAD。"""
    expected = _names(category, pages)
    result: dict[str, FieldValue] = {}
    for field in fields:
        if field.name not in expected or field.name in result or type(field.page) is not int:
            raise BusinessError(Code.BAD)
        if not 1 <= field.page <= pages:
            raise BusinessError(Code.BAD)
        percentage(field.confidence)
        value = _value(field.value)
        result[field.name] = FieldValue(
            field.name, value, field.confidence if value else "0", field.page
        )
    return tuple(result.get(name, FieldValue(name, "", "0", 1)) for name in expected)


def reviewed(
    category: str, values: dict[str, str], pages: int, previous: tuple[FieldValue, ...]
) -> tuple[FieldValue, ...]:
    """输入全量人工字段、总页数和原候选，返回带原置信度和来源的校正结果。非法值抛 BAD。"""
    if set(values) != set(_names(category, pages)):
        raise BusinessError(Code.BAD)
    result = []
    for field in parsed_fields(category, previous, pages):
        name = field.name
        value = _value(values[name])
        page = field.page
        if name in PAGES and value:
            if not re.fullmatch(r"[1-9][0-9]{0,3}", value) or int(value) > pages:
                raise BusinessError(Code.BAD)
            page = int(value)
        if not value and name not in PAGES:
            raise BusinessError(Code.BAD)
        if name == "expires" and expiry(value, date.min, 0) == "unknown":
            raise BusinessError(Code.BAD)
        result.append(FieldValue(name, value, field.confidence, page))
    return tuple(result)


def warnings(item: Entry, rules: Rules, today: date) -> tuple[str, tuple[str, ...], str | None]:
    """按已识别资料、当期配置和业务日期返回风险、缺页和有效期状态，配置无效抛 BAD。"""
    values = {field.name: field.value for field in item.fields}
    state = None
    absent: tuple[str, ...] = ()
    if item.category in ("company", "qualification"):
        state = expiry(values.get("expires", ""), today, rules.cert_warn_days)
    if item.category == "contract":
        absent = missing(values, rules.required_contract_pages)
    if state in ("expired", "expiring"):
        return state, absent, state
    if absent:
        return "missing", absent, state
    risk = "valid" if item.status == "ready" and state != "unknown" else "review"
    return risk, absent, state
