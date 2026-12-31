# 五检以当前包已确认的人工正文、套打表、条款和报价为唯一依据。只输出规则和位置。
# 证据不齐时保留待核，不向简报技能传原文，不依据历史占位符推定旧实体。
import re
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from unicodedata import normalize

from apps.api.domain.layouts import Segment
from apps.api.domain.matches import Matching
from apps.api.domain.pricing import totals
from apps.api.domain.review import KINDS, Issue
from apps.api.domain.tenders import Tender
from apps.api.domain.versions import PLACEHOLDER

_DATE = r"(\d{4})[-./年](\d{1,2})[-./月](\d{1,2})日?"
_ANNOUNCED = re.compile(r"(?:招标)?公告(?:发布|发出)?(?:日期|日|时间)?[:为]?" + _DATE)
_SIGNED = re.compile(r"(?:落款|签署|签字|签章|投标)(?:日期|日|时间)?[:为]?" + _DATE)
_MONEY = re.compile(
    r"(?:投标(?:总价|报价|总金额)|报价(?:总计|合计|总额|金额)?|总报价|总价|合计金额|人民币|小写)"
    r"(?:金额)?(?:\(小写\))?(\((?:万)?元\))?(?:为|是|:|合计)*[￥¥]?(?:人民币)?"
    # 原子组锁定整个数字，排除百分比时不回退到整数或小数的前几位。
    r"(?>([+-]?[0-9][0-9,]*(?:\.[0-9]+)?))(?!%)(万元|元)?"
)
_UPPER = re.compile(
    r"(?:人民币|大写[:为]?)?([零壹贰叁肆伍陆柒捌玖拾佰仟万亿兆]{1,64}[元圆](?:整|正|[零壹贰叁肆伍陆柒捌玖角分]+))"
)
_FIELD = {
    "CODE": (re.compile(r"(?:项目|招标)(?:编号|代码)[:为是]([a-zA-Z0-9./_-]+)"), "项目编号"),
    "PROJECT": (re.compile(r"项目名(?:称)?[:为是]([^,。;、|]+)"), "项目名称"),
    "BUYER": (
        re.compile(r"(?:甲方|业主|采购人|招标人|采购单位)(?:名称)?[:为是]([^,。;、|]+)"),
        "招标人",
    ),
    "DURATION": (
        re.compile(r"(?:计划|总)?工期[:为是]?(\d+(?:个)?(?:日历天|工作日|天|日|月|年))"),
        "工期",
    ),
    "VALIDITY": (
        re.compile(
            r"投标有效期(?:自投标截止日(?:期)?起)?[:为是]?(\d+(?:个)?(?:日历天|工作日|天|日|月|年))"
        ),
        "投标有效期",
    ),
}


@dataclass(frozen=True)
class Inputs:
    title: str
    opening: date | None
    tender: Tender
    matched: Matching
    parts: tuple[Segment, ...]
    legacy: tuple[str, ...]
    incomplete: bool


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", normalize("NFKC", value))


def _located(rule: str, title: str, part: Segment, risk: str = "red", anchor: str = "") -> Issue:
    return Issue(
        "", "consistency", rule, title, risk, 4, part.section, part.row, part.column, anchor
    )


def _date(match: re.Match[str]) -> date | None:
    try:
        return date(*map(int, match.groups()))
    except ValueError:
        return None


def _value(value: str) -> str:
    return re.sub(r"(?<=\d)(?:日历天|日)$", "天", value)


def _references(data: Inputs) -> dict[str, dict[str, str]]:
    known = {
        "PROJECT": {_compact(data.title): ""},
        "CODE": {_compact(data.tender.tender_code): ""} if data.tender.tender_code else {},
    }
    for key, (pattern, _) in _FIELD.items():
        if key in known:
            continue
        values = {}
        for clause in data.tender.clauses:
            for match in pattern.finditer(_compact(clause.text)):
                values[_value(match[1])] = clause.id
        known[key] = values
    return known


def _labeled(parts: tuple[Segment, ...]) -> list[tuple[Segment, str]]:
    result = []
    previous = None
    for part in parts:
        text = _compact(part.text)
        if (
            previous
            and part.kind == "cell"
            and previous.section == part.section
            and previous.row == part.row
        ):
            label = _compact(previous.text).rstrip(":")
            if re.fullmatch(
                r"(?:(?:投标总价|投标报价|总报价|报价金额)(?:\(万?元\))?|项目编号|招标人|工期|项目名称|投标有效期|落款日期)",
                label,
            ):
                text = label + ":" + text
        result.append((part, text))
        previous = part
    return result


def _fields(data: Inputs, rows: list[tuple[Segment, str]]) -> list[Issue]:
    sources = _references(data)
    issues = []
    for key, (pattern, label) in _FIELD.items():
        expected = sources[key]
        found = ((part, m) for part, text in rows for m in pattern.finditer(text))
        for part, match in found:
            if len(expected) != 1:
                issues.append(_located(key, label + "依据缺失或不唯一，请核对。", part, "amber"))
            elif _value(match[1]) not in expected:
                issues.append(
                    _located(
                        key,
                        label + "与已确认依据不一致，请核对。",
                        part,
                        anchor=next(iter(expected.values())),
                    )
                )
    return issues


def _factor(unit: str | None) -> int:
    return 10000 if unit in ("元", "(元)") else 1


def _prices(data: Inputs, rows: list[tuple[Segment, str]]) -> list[Issue]:
    view = totals(data.matched.offer, None)
    issues = []
    for part, text in rows:
        for amount in _MONEY.finditer(text):
            raw = amount[2]
            if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", raw):
                issues.append(_located("AMOUNT", "报价数字格式不明确，请核对。", part, "amber"))
                continue
            value = Decimal(raw.replace(",", ""))
            if not amount[1] and not amount[3]:
                issues.append(_located("AMOUNT", "报价缺少明确单位，请核对。", part, "amber"))
            elif value != Decimal(view.totalWan) * _factor(amount[3] or amount[1]):
                issues.append(_located("AMOUNT", "投标总价与确认报价不符，请核对。", part))
        for upper in _UPPER.finditer(text):
            normalized = upper[1].replace("圆", "元").replace("正", "整")
            if "人民币" + normalized != view.rmb_upper:
                issues.append(_located("UPPER", "人民币大写与确认报价不符，请核对。", part))
    return issues


def _dates(data: Inputs, rows: list[tuple[Segment, str]]) -> list[Issue]:
    announced = {
        _date(m): c.id for c in data.tender.clauses for m in _ANNOUNCED.finditer(_compact(c.text))
    }
    start = next(iter(announced)) if len(announced) == 1 else None
    anchor = announced.get(start, "") if start else ""
    results = []
    for part, text in rows:
        for hit in _SIGNED.finditer(text):
            signed = _date(hit)
            if signed is None:
                results.append(_located("SIGN_DATE", "落款日期无效，请核对。", part))
            elif not start or not data.opening:
                results.append(
                    _located("SIGN_DATE", "公告日或开标日依据不足，请核对。", part, "amber")
                )
            elif not start <= signed <= data.opening:
                results.append(
                    _located("SIGN_DATE", "落款日期超出公告日至开标日范围。", part, anchor=anchor)
                )
            else:
                results.append(
                    _located("SIGN_DATE", "落款日期位于公告日至开标日内。", part, "green", anchor)
                )
    return results or [
        Issue("", "consistency", "SIGN_DATE", "缺少明确落款日期，请核对。", "amber", 4)
    ]


def _legacy(data: Inputs, rows: list[tuple[Segment, str]]) -> list[Issue]:
    current = {_compact(data.title), *_references(data)["BUYER"]}
    names = {_compact(v) for v in data.legacy if v.strip() and "【" not in v} - current
    issues = [
        _located("LEGACY", "发现历史名称残留，请核对当前项目。", part)
        for part, text in rows
        if any(name in text for name in names)
    ]
    if data.incomplete:
        issues.append(
            Issue(
                "",
                "consistency",
                "LEGACY_UNVERIFIED",
                "历史甲方依据不完整，请人工复核。",
                "amber",
                4,
            )
        )
    return issues or [Issue("", "consistency", "LEGACY", "未命中已核实的历史名称。", "green", 4)]


def _matches(data: Inputs) -> list[Issue]:
    actions = {decision.finding: decision.action for decision in data.matched.decisions}
    issues = []
    for item in data.matched.findings:
        deferred = actions.get(item.id) == "deferred"
        if not deferred and item.risk == "green":
            continue
        title = "阶段二暂不响应，请复核。" if deferred else "材料或报价仍有风险，请核对。"
        issues.append(
            Issue(
                "",
                "deferred" if deferred else "redlines",
                item.rule,
                title,
                item.risk,
                2,
                anchor_id=item.anchor_id,
                finding=item.id,
            )
        )
    return issues


def scan(data: Inputs) -> tuple[Issue, ...]:
    """按已授权快照返回五检定位项。排版须已独立复验，核算依据无效抛业务错误。"""
    rows = _labeled(data.parts)
    issues = _matches(data)
    for part in data.parts:
        if PLACEHOLDER.search(_compact(part.text)):
            issues.append(
                replace(
                    _located("PLACEHOLDER", "正文存在待补充项，请核对。", part, "amber"),
                    kind="placeholders",
                )
            )
    issues.extend(_prices(data, rows))
    issues.extend(_fields(data, rows))
    issues.extend(_legacy(data, rows))
    issues.extend(_dates(data, rows))
    issues.append(Issue("", "consistency", "SEAL", "已核验排版签章位。", "green", 5))
    issues.append(Issue("", "diff", "DIFF", "排版及零字差异复验通过。", "green", 5))
    for kind, title in (
        ("redlines", "无额外未处理废标项。"),
        ("deferred", "无暂不响应遗留。"),
        ("placeholders", "未发现待补充标记。"),
    ):
        if not any(i.kind == kind for i in issues):
            issues.append(
                Issue("", kind, kind.upper(), title, "green", 2 if kind != "placeholders" else 4)
            )
    ordered = sorted(dict.fromkeys(issues), key=lambda item: KINDS.index(item.kind))
    return tuple(replace(item, id=f"i-{i}") for i, item in enumerate(ordered, 1))
