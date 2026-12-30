# 按确认过的选包快照、资料版本与报价作确定性判断，每项保留规则和原文锚点。
# 不调用模型或搜索服务，召回候选不能替代经人工复核的证明。
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from apps.api.domain.certificates import expiry
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry, Rules
from apps.api.domain.matches import Evidence, Finding, Material, Offer
from apps.api.domain.pricing import price_findings
from apps.api.domain.scoring import MINIMUM_COUNT, check_material, fields, performance, supports
from apps.api.domain.tenders import Clause, Tender

_LIMIT = re.compile(
    r"(?:最高(?:投标|报价)?限价|限价|报价上限)[^0-9。\n]{0,15}([0-9]+(?:\.[0-9]+)?)\s*万元"
)
_PROOF = {
    "STAR_1": ("catalog", "screenshot", "commitment"),
    "STAR_3": ("compatLetter", "compatProof"),
}
_LABEL = {
    "catalog": "数据库公告目录",
    "screenshot": "目录截图",
    "commitment": "信创承诺书",
    "compatLetter": "兼容承诺书",
    "compatProof": "兼容测试证明",
}
_MARKS = {
    "CERTIFICATE": r"电磁兼容|17626",
    "STAR_1": r"[*★▲]1(?!\d)|数据库.{0,18}目录",
    "STAR_3": r"[*★▲]3(?!\d)|兼容.{0,6}监控|监控.{0,6}兼容",
    "PERFORMANCE": r"同类业绩|销售业绩|业绩评分",
    "POWER": r"输入功率",
    "WIND": r"抗风",
    "SHELL": r"外壳|壳体|主要部件材质",
    "LIMIT": r"限价|报价上限",
    "OMISSION": r"缺漏项",
    "PARTS": r"零整比|整机解体",
}


@dataclass(frozen=True)
class Facts:
    end: date | None
    rules: Rules
    materials: tuple[Material, ...]
    entries: dict[int, Entry]


def _text(item: Clause) -> str:
    return item.text.replace("**", "").replace(chr(96), "")


def cap(tender: Tender) -> str | None:
    """返回当前选包的明确限价。冲突时不放宽上限，多条矛盾的原文须复核。"""
    amounts = {Decimal(n) for item in tender.clauses for n in _LIMIT.findall(_text(item))}
    if len(amounts) > 1:
        return None
    if tender.max_bid_limit_wan:
        amounts.add(Decimal(tender.max_bid_limit_wan))
    if not amounts:
        return None
    value = min(amounts)
    if value <= 0 or value.as_tuple().exponent not in (0, -1, -2):
        return None
    return format(value, ".2f")


def _refs(facts: Facts, roles: tuple[str, ...]) -> tuple[Evidence, ...]:
    refs: list[Evidence] = []
    for item in facts.materials:
        if item.purpose not in roles:
            continue
        entry = facts.entries[item.id]
        pages = {field.page for field in entry.fields if field.value}
        refs.extend(Evidence("asset", entry.id, entry.revision, page) for page in sorted(pages))
    return tuple(refs)


def _certificate(facts: Facts, anchor: str) -> Finding:
    reasons = []
    risk = "green"
    missing = []
    for item in facts.materials:
        if item.purpose != "certificate":
            continue
        entry = facts.entries[item.id]
        values = fields(entry)
        if not supports(item, entry):
            continue
        end = values.get("expires", "")
        state = expiry(end, facts.end, facts.rules.cert_warn_days) if facts.end else "unknown"
        reasons.append(f"{values.get('code', '证书')} 有效至 {end}，截止日 {facts.end or '待核'}")
        if state != "valid":
            risk = "red" if state == "expired" or risk == "red" else "amber"
            missing.append("expiry" if facts.end else "deadline")
    if not reasons:
        risk = "red"
        missing.append("certificate")
    return Finding(
        anchor + ":CERTIFICATE",
        anchor,
        "qualification",
        "CERTIFICATE",
        risk,
        "。".join(reasons) or "未找到已复核的电磁兼容证明。",
        tuple(dict.fromkeys(missing)),
        _refs(facts, ("certificate",)),
    )


def _star(facts: Facts, anchor: str, rule: str) -> Finding:
    roles = _PROOF[rule]
    proven = set()
    for item in facts.materials:
        if item.purpose not in roles:
            continue
        entry = facts.entries[item.id]
        if entry.category == "qualification":
            if not facts.end or expiry(fields(entry).get("expires", ""), facts.end, 0) not in (
                "valid",
                "expiring",
            ):
                continue
        if supports(item, entry):
            proven.add(item.purpose)
    absent = tuple(p for p in roles if p not in proven)
    reason = "缺少" + "、".join(_LABEL[p] for p in absent) if absent else "已核对规定证明材料。"
    return Finding(
        anchor + ":" + rule,
        anchor,
        "redlines",
        rule,
        "red" if absent else "green",
        reason,
        absent,
        _refs(facts, roles),
    )


def _contracts(facts: Facts, anchor: str) -> Finding:
    result = performance(facts.materials, facts.entries, facts.end, facts.rules)
    absent = result.missing if result.pending else ()
    risk = "amber" if result.pending else "green"
    if len(result.valid) < MINIMUM_COUNT:
        risk = "red"
        absent = (*absent, "count")
    reason = (
        f"有效 {len(result.valid)} 项（{'、'.join(result.valid)}），资格占用前两项，"
        f"业绩得分 {result.score}。剔除 {'、'.join(result.rejected) or '无'}。"
        f"待核 {'、'.join(result.pending) or '无'}。"
    )
    return Finding(
        anchor + ":PERFORMANCE",
        anchor,
        "scoring",
        "PERFORMANCE",
        risk,
        reason,
        absent,
        _refs(facts, ("contract",)),
    )


def _aluminum(value: str) -> bool:
    return bool(re.fullmatch("铝合金(?:外壳|壳体)?", value))


def shell_deduction(tender: Tender, offer: Offer) -> str:
    """根据已确认的铝合金要求及实填材质返回一次扣分。缺参数时保留待核。"""
    value = next((p.value for p in offer.parameters if p.key == "shell"), "")
    if (
        value
        and not _aluminum(value)
        and any(
            "铝合金" in _text(c) and re.search(_MARKS["SHELL"], _text(c)) for c in tender.clauses
        )
    ):
        return "2.00"
    return "0.00"


def _technical(rule: str, item: Clause, parameters: dict[str, str]) -> Finding:
    key = {"POWER": "powerW", "WIND": "windMs", "SHELL": "shell"}[rule]
    value = parameters.get(key, "")
    good = False
    reason = "缺少可核对的要求或实测参数。"
    text = _text(item)
    if rule == "SHELL" and value and "铝合金" in text:
        good = _aluminum(value)
        reason = "铝合金材质符合要求。" if good else "外壳材质与铝合金要求不符，扣 2 分。"
    if rule != "SHELL" and value:
        unit = "W" if rule == "POWER" else "m/s"
        match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*" + unit, text, re.I)
        if match:
            bound = Decimal(match[1])
            good = Decimal(value) <= bound if rule == "POWER" else Decimal(value) >= bound
            sign = {
                ("POWER", True): "≤",
                ("POWER", False): ">",
                ("WIND", True): "≥",
                ("WIND", False): "<",
            }[rule, good]
            reason = f"{value} {unit} {sign} {bound} {unit}，" + ("满足。" if good else "负偏离。")
    risk = "green" if good else ("red" if item.critical else "amber")
    return Finding(
        item.id + ":" + rule, item.id, "technical", rule, risk, reason, () if good else (key,)
    )


def _verify(facts: Facts) -> None:
    for item in facts.materials:
        if item.id not in facts.entries:
            raise BusinessError(Code.STALE)
        check_material(item, facts.entries[item.id])


def evaluate(
    tender: Tender,
    end: date | None,
    rules: Rules,
    offer: Offer,
    materials: tuple[Material, ...],
    entries: dict[int, Entry],
) -> tuple[Finding, ...]:
    """输入当前包、截止日、规则、报价和材料，返回可追溯判断。错包、旧证据或缺失锚点拒绝。"""
    facts = Facts(end, rules, materials, entries)
    _verify(facts)
    parameters = {p.key: p.value for p in offer.parameters}
    anchors: dict[str, str] = {}
    result = []
    for clause in tender.clauses:
        if not tender.package or clause.line.package not in ("", tender.package):
            raise BusinessError(Code.DENIED)
        keys = [code for code, pattern in _MARKS.items() if re.search(pattern, _text(clause))]
        if not keys and (clause.critical or any(s in _text(clause) for s in rules.star_symbols)):
            result.append(
                Finding(
                    clause.id + ":MANUAL",
                    clause.id,
                    "redlines",
                    "MANUAL",
                    "red",
                    "硬性条款需补充可定位的证明。",
                    ("evidence",),
                )
            )
        for code in keys:
            anchors.setdefault(code, clause.id)
            if code in ("POWER", "WIND", "SHELL"):
                result.append(_technical(code, clause, parameters))
    if "CERTIFICATE" in anchors:
        result.append(_certificate(facts, anchors["CERTIFICATE"]))
    for rule in _PROOF:
        if rule in anchors:
            result.append(_star(facts, anchors[rule], rule))
    if "PERFORMANCE" in anchors:
        result.append(_contracts(facts, anchors["PERFORMANCE"]))
    result.extend(price_findings(offer, cap(tender), rules.limit_warn_pct, anchors))
    return tuple(result)
