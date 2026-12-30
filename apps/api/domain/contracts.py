# 校验允许修改的规则参数与合同关键页。
# 不读取数据库，不允许修改硬性判断及公式。
import re
from collections.abc import Mapping
from decimal import Decimal

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Rules

PAGES = ("stamp", "date", "scope")
SYMBOLS = ("*", "★", "▲")
PERCENT = re.compile(r"(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,2})?")


def percentage(value: str) -> Decimal:
    """将十进制百分比字符串转换为定点值，超出 0 到 100 或精度非法抛 BAD。"""
    if not isinstance(value, str) or not PERCENT.fullmatch(value) or Decimal(value) > 100:
        raise BusinessError(Code.BAD)
    return Decimal(value)


def _selection(values: tuple[str, ...], allowed: tuple[str, ...]) -> bool:
    return bool(values) and len(set(values)) == len(values) and set(values) <= set(allowed)


def check_rules(rules: Rules) -> None:
    """校验配置快照的四类白名单，不返回数据，缺少必选项或越界抛 BAD。"""
    if (
        type(rules.cert_warn_days) is not int
        or not 1 <= rules.cert_warn_days <= 730
        or percentage(rules.limit_warn_pct) < 50
        or not _selection(rules.star_symbols, SYMBOLS)
        or not _selection(rules.required_contract_pages, PAGES)
    ):
        raise BusinessError(Code.BAD)


def missing(values: Mapping[str, str], required: tuple[str, ...]) -> tuple[str, ...]:
    """输入已验证页码和必备项，按配置顺序返回缺页代号，配置非法抛 BAD。"""
    if not _selection(required, PAGES):
        raise BusinessError(Code.BAD)
    return tuple(name for name in required if not values.get(name))
