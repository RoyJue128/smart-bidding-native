"""Pure Decimal reference calculators & deterministic invariant checkers for bid-workbench-v1."""
from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

RMB_DIGITS = "零壹贰叁肆伍陆柒捌玖"
SMALL_UNITS = ("", "拾", "佰", "仟")
BIG_UNITS = ("", "万", "亿", "兆")


def quantize_decimal(value: Decimal, places: str) -> Decimal:
    """Round Decimal using standard half-up strategy."""
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def calc_benchmark_price(bids_wan: list[str]) -> Decimal:
    """Compute trimmed benchmark price in wan to 6 decimal places."""
    vals = sorted(Decimal(v) for v in bids_wan)
    n = len(vals)
    if n == 0:
        raise ValueError("Effective bid count must be >= 1")
    if n > 10:
        trimmed = vals[2:-2]
    elif n > 5:
        trimmed = vals[1:-1]
    else:
        trimmed = vals
    mean = sum(trimmed, Decimal("0")) / Decimal(len(trimmed))
    return quantize_decimal(mean, "0.000001")


def calc_price_score(bid_wan: str, benchmark_wan: str) -> Decimal:
    """Compute price score: 35 - 0.5 * deviation_pct, clamped to [25.00, 45.00]."""
    bench = Decimal(benchmark_wan)
    if bench <= 0:
        raise ValueError("Benchmark price must be positive")
    dev_pct = (Decimal(bid_wan) - bench) / bench * Decimal("100")
    raw = Decimal("35") - Decimal("0.5") * dev_pct
    clamped = min(Decimal("45"), max(Decimal("25"), raw))
    return quantize_decimal(clamped, "0.01")


def _convert_four_digit_group(group_val: int) -> str:
    chars: list[str] = []
    pending_zero = False
    for pos in range(3, -1, -1):
        digit = (group_val // (10**pos)) % 10
        if digit == 0:
            if chars:
                pending_zero = True
            continue
        if pending_zero:
            chars.append("零")
            pending_zero = False
        chars.append(RMB_DIGITS[digit] + SMALL_UNITS[pos])
    return "".join(chars)


def _convert_integer_part(integer_part: int) -> str:
    if integer_part == 0:
        return "零"
    groups: list[int] = []
    tmp = integer_part
    while tmp > 0:
        groups.append(tmp % 10000)
        tmp //= 10000
    parts: list[str] = []
    need_zero = False
    for idx in range(len(groups) - 1, -1, -1):
        g_val = groups[idx]
        if g_val == 0:
            if parts:
                need_zero = True
            continue
        if need_zero or (parts and g_val < 1000):
            parts.append("零")
            need_zero = False
        parts.append(_convert_four_digit_group(g_val) + BIG_UNITS[idx])
    return "".join(parts)


def to_rmb_uppercase(amount_yuan: str) -> str:
    """Convert Decimal yuan string into Chinese RMB uppercase text."""
    amt = quantize_decimal(Decimal(amount_yuan), "0.01")
    if amt < 0:
        raise ValueError("Amount cannot be negative")
    cents_total = int(amt * 100)
    integer_part, cents = divmod(cents_total, 100)
    jiao, fen = divmod(cents, 10)
    int_str = _convert_integer_part(integer_part)

    if jiao == 0 and fen == 0:
        return f"{int_str}元整"
    frac = ""
    if jiao > 0:
        frac += f"{RMB_DIGITS[jiao]}角"
    elif integer_part > 0:
        frac += "零"
    if fen > 0:
        frac += f"{RMB_DIGITS[fen]}分"
    return f"{int_str}元{frac}"


def classify_cert_risk(expire_iso: str, ref_iso: str, warn_days: int = 60) -> str:
    """Deterministic certificate expiry classification: red / yellow / green."""
    days_left = (date.fromisoformat(expire_iso) - date.fromisoformat(ref_iso)).days
    if days_left < 0:
        return "red"
    if days_left <= warn_days:
        return "yellow"
    return "green"


def check_zero_char_diff(baseline: list[str], rendered: list[str]) -> tuple[bool, int, int]:
    """Verify normalized paragraph-level 0-char Diff & SHA-256 identity."""
    norm_base = [p.replace("\r\n", "\n").replace("\r", "\n") for p in baseline]
    norm_rend = [p.replace("\r\n", "\n").replace("\r", "\n") for p in rendered]
    base_hashes = [hashlib.sha256(p.encode("utf-8")).hexdigest() for p in norm_base]
    rend_hashes = [hashlib.sha256(p.encode("utf-8")).hexdigest() for p in norm_rend]
    base_joined = "\n".join(norm_base)
    rend_joined = "\n".join(norm_rend)
    added = max(0, len(rend_joined) - len(base_joined))
    deleted = max(0, len(base_joined) - len(rend_joined))
    if base_hashes == rend_hashes and base_joined == rend_joined:
        return True, 0, 0
    if added == 0 and deleted == 0:
        mismatches = sum(1 for a, b in zip(base_joined, rend_joined) if a != b)
        added = max(1, mismatches)
        deleted = max(1, mismatches)
    return False, added, deleted
