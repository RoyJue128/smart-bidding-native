# 将网页和导入报价按万元定点规格统一校验、逐行取整并汇总。
# 基准价只用于假设试算，绝不写回真实报价或接受外部公式。
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.api.domain.errors import BusinessError, Code, SheetError
from apps.api.domain.matches import Finding, Offer, Price

CENT = Decimal("0.01")
MICRO = Decimal("0.000001")
MAX_WAN = Decimal("999999999999.99")
MAX_ROWS = 1000
ROLES = ("item", "whole", "part")
TECH_KEYS = ("powerW", "windMs", "shell")
MIN_PRICE_SCORE = Decimal(25)
MAX_PRICE_SCORE = Decimal(45)
OMISSION_PERCENT = 15
_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_GROUPS = ("", "万", "亿", "兆")


def _group(value: int) -> str:
    result = ""
    for index, digit in enumerate(f"{value:04}"):
        if digit != "0":
            result += _DIGITS[int(digit)] + ("仟", "佰", "拾", "")[index]
        elif result and not result.endswith("零"):
            result += "零"
    return result.rstrip("零")


def _uppercase(wan: str) -> str:
    # 分项已按万元两位舍入，换算到人民币元不会留下角分。
    amount = int(Decimal(wan) * 10000)
    result = ""
    gap = False
    for power in reversed(range(len(_GROUPS))):
        group = amount // 10000**power % 10000
        if not group:
            gap = bool(result)
            continue
        if result and (gap or group < 1000):
            result += "零"
        result += _group(group) + _GROUPS[power]
        gap = False
    return f"人民币{result or '零'}元整"


@dataclass(frozen=True)
class Totals:
    subtotalsWan: tuple[str, ...]
    totalWan: str
    partsWan: str
    ratio: str | None
    limitWan: str | None
    roundingRequired: bool

    @property
    def rmb_upper(self) -> str:
        """按本版核算值返回人民币大写整元，供四表复用，不另存可编辑金额。"""
        return _uppercase(self.totalWan)


@dataclass(frozen=True)
class Trial:
    benchmarkWan: str
    deviationPct: str
    score: str
    hypothetical: bool = True


def _money(value: Decimal) -> str:
    return str(value.quantize(CENT, rounding=ROUND_HALF_UP))


def _value(text: str, digits: int, scale: int, *, positive: bool = False) -> Decimal:
    if not isinstance(text, str) or not re.fullmatch(
        rf"(?:0|[1-9][0-9]{{0,{digits - 1}}})(?:\.[0-9]{{1,{scale}}})?", text
    ):
        raise BusinessError(Code.BAD)
    amount = Decimal(text)
    if positive and not amount:
        raise BusinessError(Code.BAD)
    return amount


def _number(
    text: str, index: int, key: str, digits: int, scale: int, positive: bool = False
) -> Decimal:
    try:
        return _value(text, digits, scale, positive=positive)
    except BusinessError:
        raise SheetError(index, key) from None


def _text(value: str) -> bool:
    return bool(
        value.strip()
        and len(value) <= 120
        and not re.search(r"[\x00-\x1f]", value)
        and value.lstrip()[0] not in "=+-@"
    )


def _line(item: Price, index: int) -> tuple[Decimal, Decimal]:
    if not _text(item.item_name):
        raise SheetError(index, "itemName")
    if item.role not in ROLES:
        raise SheetError(index, "role")
    qty = _number(item.qty, index, "qty", 10, 2, True)
    unit = _number(item.unit_price_wan, index, "unitPriceWan", 10, 4)
    if qty * unit > MAX_WAN:
        raise SheetError(index, "unitPriceWan")
    return qty * unit, unit


def _parameters(offer: Offer) -> None:
    seen = set()
    for index, param in enumerate(offer.parameters, 2):
        if param.key not in TECH_KEYS or param.key in seen:
            raise SheetError(index, "key")
        if not _text(param.value):
            raise SheetError(index, "value")
        if param.key != "shell":
            _number(param.value, index, "value", 10, 4, True)
        seen.add(param.key)


def totals(offer: Offer, limit: str | None) -> Totals:
    """校验整份报价和参数，返回逐项小计、总价和零整比。非法字段抛带位置的业务错误。"""
    if len(offer.rows) > MAX_ROWS:
        raise SheetError(MAX_ROWS + 2, "row")
    _parameters(offer)
    whole = None
    total = parts = Decimal(0)
    subtotals = []
    rounded = False
    for index, item in enumerate(offer.rows, 2):
        exact, unit = _line(item, index)
        subtotal = exact.quantize(CENT, rounding=ROUND_HALF_UP)
        rounded = rounded or subtotal != exact
        subtotals.append(str(subtotal))
        if item.role == "whole":
            if whole is not None:
                raise SheetError(index, "role")
            whole = unit
        if item.role == "part":
            parts += subtotal
        else:
            total += subtotal
        if max(total, parts) > MAX_WAN:
            raise SheetError(index, "row")
    _number(offer.omitted_wan, 1, "omittedWan", 12, 2)
    cap = _money(_value(limit, 12, 2, positive=True)) if limit is not None else None
    ratio = _money(parts / whole) if whole and parts else None
    return Totals(tuple(subtotals), _money(total), _money(parts), ratio, cap, rounded)


def _rows(offer: Offer) -> tuple[tuple[str, Decimal, Decimal, str], ...]:
    return tuple(
        (row.item_name, Decimal(row.qty), Decimal(row.unit_price_wan), row.role)
        for row in offer.rows
    )


def _parameters_by_key(offer: Offer) -> dict[str, Decimal | str]:
    return {p.key: p.value if p.key == "shell" else Decimal(p.value) for p in offer.parameters}


def same_offer(previous: Offer, current: Offer) -> bool:
    """比较两份已校验的报价与参数。保留分项顺序和原始精度，忽略尾零与舍入确认标志。"""
    return (
        _rows(previous) == _rows(current)
        and Decimal(previous.omitted_wan) == Decimal(current.omitted_wan)
        and _parameters_by_key(previous) == _parameters_by_key(current)
    )


def threshold(view: Totals, warning: str) -> str:
    """以当前报价、限价及临近百分数返回风险。缺依据待核，超过限价直接红。"""
    if view.limitWan is None or not Decimal(view.totalWan):
        return "amber"
    price, cap = Decimal(view.totalWan), Decimal(view.limitWan)
    if price > cap:
        return "red"
    return "amber" if price * 100 >= cap * Decimal(warning) else "green"


def omission(total: str, missing: str) -> str:
    """按已校验缺漏金额和总额比较，返回硬性否决、澄清或通过，不按显示比例判定。"""
    if not Decimal(total):
        return "amber"
    if Decimal(missing) * 100 >= Decimal(total) * OMISSION_PERCENT:
        return "red"
    return "amber" if Decimal(missing) else "green"


def benchmark(bids: tuple[str, ...]) -> str:
    """输入有效投标报价，按家数截尾并返回六位万元均价。空集或非法报价拒绝。"""
    if not 1 <= len(bids) <= MAX_ROWS:
        raise BusinessError(Code.BAD)
    values = sorted(_value(x, 12, 2, positive=True) for x in bids)
    trim = 2 if len(bids) > 10 else int(len(bids) > 5)
    kept = values[trim : len(values) - trim]
    return str((sum(kept, Decimal(0)) / len(kept)).quantize(MICRO, rounding=ROUND_HALF_UP))


def trial(price: str, base: str) -> Trial:
    """按保存的报价和假设基准价返回偏差百分比及试算分数，零值和非法精度抛 BAD。"""
    actual = _value(price, 12, 2, positive=True)
    standard = _value(base, 12, 6, positive=True)
    deviation = (actual - standard) * 100 / standard
    score = max(MIN_PRICE_SCORE, min(MAX_PRICE_SCORE, 35 - Decimal("0.5") * deviation))
    return Trial(format(standard, ".6f"), _money(deviation), _money(score))


def price_findings(
    offer: Offer, limit: str | None, warning: str, anchors: dict[str, str]
) -> list[Finding]:
    """按确认过的报价、预警比例、限价和原文锚点返回定点核算结果，不接受客户端结论。"""
    view = totals(offer, limit)
    risk = threshold(view, warning)
    price = view.totalWan
    reason = f"报价 {price} 万元，限价 {view.limitWan or '待确认'} 万元。"
    absent = (
        "limit"
        if not view.limitWan
        else ("price" if risk == "red" or not Decimal(price) else "warning")
    )
    gap = omission(price, offer.omitted_wan)
    ratio = view.ratio
    checks = (
        ("LIMIT", risk, reason, absent),
        ("OMISSION", gap, f"缺漏 {offer.omitted_wan} 万元，达到总价 15% 否决。", "omitted"),
        (
            "PARTS",
            "green" if ratio else "amber",
            f"零整比 {ratio or '待核对整机价与配件价'}。",
            "whole" if Decimal(view.partsWan) else "parts",
        ),
    )
    result = []
    for code, level, text, key in checks:
        anchor = anchors.get(code, "")
        if not anchor and code == "OMISSION" and not Decimal(offer.omitted_wan):
            continue
        if not anchor and code == "PARTS" and not any(r.role == "part" for r in offer.rows):
            continue
        result.append(
            Finding(
                (anchor or "project") + ":" + code,
                anchor,
                "pricing",
                code,
                level,
                text,
                () if level == "green" else (key,),
            )
        )
    return result
