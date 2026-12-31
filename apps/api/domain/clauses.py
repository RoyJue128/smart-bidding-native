# 按授权范围校验解析锚点、归并本地候选、计算风险并控制人工确认。
# 不解析文件、不发起模型调用、不把候选的分数当成确认。
import re
from dataclasses import replace
from decimal import ROUND_DOWN, Decimal

from apps.api.domain.contracts import percentage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tender_input import ocr_score
from apps.api.domain.tenders import Candidate, Clause, Line

TABLES = ("metadata", "redlines", "scoring", "qualification", "supply", "templates")
SECTIONS = tuple(f"sec-{number:02}" for number in range(1, 13))
MINIMUM = 85
LOCAL_NOTICE = "仅本机处理，请对照原文单条复核。"
HARD = re.compile(r"废标|否决|无效(投标|标书)|投标无效|不予受理|实质性|不得偏离|取消投标资格")
STAR = re.compile(r"(?<![0-9*])\*(?!\*)|(?<!\*)\*(?![\d*])")
_SINGLE = (
    "最高投标限价|最高报价限价|预算控制价|报价上限|最高限价",
    "投标保证金",
    "投标有效期",
    "开标时间",
    "投标截止时间",
)
_TAGS = (
    (r"评分|评标|得分|分值|扣分|加分", "scoring", 4),
    (r"资格|资质|证书|业绩|许可证", "qualification", 3),
    (r"保证金|有效期", "metadata", 9),
    (r"限价|报价|预算|金额|[0-9]万?元", "metadata", 8),
    (r"供货清单|数量|交付清单", "supply", 6),
    (r"接口|信创|兼容", "supply", 10),
    (r"售后|验收|质保", "supply", 11),
    (r"参数|技术|规格|性能", "supply", 5),
    (r"商务|合同|付款", "metadata", 7),
    (r"日期|时间|开标|\d{4}[-年/.]", "metadata", 1),
)


def _classify(line: Line, candidate: Candidate | None, critical: bool) -> tuple[str, str]:
    if line.template:
        return "templates", "sec-12"
    if critical:
        return "redlines", "sec-02"
    for pattern, table, number in _TAGS:
        if re.search(pattern, line.text):
            return table, SECTIONS[number - 1]
    if line.is_table:
        return "supply", "sec-06"
    if candidate is not None:
        return candidate.table, candidate.section
    return "metadata", "sec-01"


def _score(line: Line, candidate: Candidate | None) -> str | None:
    score = ocr_score(line.confidence)
    if score is None or line.uncertain:
        return None
    if candidate:
        if candidate.confidence is None:
            return None
        score = min(score, percentage(candidate.confidence))
    return str(score.quantize(Decimal("0.01"), rounding=ROUND_DOWN))


def _clause(document: int, line: Line, stars: tuple[str, ...]) -> Clause:
    star = any((bool(STAR.search(line.text)) if s == "*" else s in line.text) for s in stars)
    critical = star or bool(HARD.search(line.text))
    table, section = _classify(line, None, critical)
    critical = critical or table == "redlines"
    confidence = _score(line, None)
    risk = "red" if critical else "green"
    if not critical and (confidence is None or Decimal(confidence) < MINIMUM):
        risk = "amber"
    return Clause(
        f"d{document}-{line.ref}",
        document,
        line,
        table,
        section,
        confidence,
        risk,
        critical,
        star,
        "rule",
        line.text,
    )


def _keys(item: Clause) -> tuple[str, ...]:
    keys = ["条号/" + item.line.number] if item.line.number.strip() else []
    keys.extend(pattern for pattern in _SINGLE if re.search(pattern, item.line.text))
    return tuple(keys)


def _conflicts(items: tuple[Clause, ...]) -> tuple[Clause, ...]:
    chapters: dict[str, set[str]] = {}
    for item in items:
        for key in _keys(item):
            chapters.setdefault(key, set()).add(item.line.chapter)
    return tuple(
        replace(item, confidence=None, risk="red" if item.critical else "amber")
        if any(len(chapters[key]) > 1 for key in _keys(item))
        else item
        for item in items
    )


def scan(document: int, lines: tuple[Line, ...], stars: tuple[str, ...]) -> tuple[Clause, ...]:
    """对一个文件的本包和公共片段执行硬扫，返回带来源的规则底稿。分数非法抛 BAD。"""
    return tuple(_clause(document, line, stars) for line in lines)


def merge(scanned: tuple[Clause, ...], candidates: dict[str, Candidate]) -> tuple[Clause, ...]:
    """按同一次扫描的引用合并本机候选。硬性结论和范本不被覆盖，跨章矛盾保留双方。"""
    items = []
    for item in scanned:
        line = item.line
        candidate = candidates.get(line.ref)
        if candidate is None:
            items.append(item)
            continue
        table, section = _classify(line, candidate, item.critical)
        critical = item.critical or table == "redlines"
        confidence = _score(line, candidate)
        risk = "amber" if confidence is None or percentage(confidence) < MINIMUM else "green"
        items.append(
            replace(
                item,
                table=table,
                section=section,
                critical=critical,
                risk="red" if critical else risk,
                confidence=confidence,
            )
        )
    return _conflicts(tuple(items))


def build(
    document: int, lines: tuple[Line, ...], candidates: dict[str, Candidate], stars: tuple[str, ...]
) -> tuple[Clause, ...]:
    """输入单文档已选范围和本章候选，按来源合并一次并保留冲突原文。非法分数抛 BAD。"""
    return merge(scan(document, lines, stars), candidates)


def individual(item: Clause) -> bool:
    """输入条款，返回是否要求逐条确认。分数不合法时抛 BAD。"""
    return (
        item.isolated
        or item.fallback
        or item.critical
        or item.star
        or item.risk == "red"
        or item.line.uncertain
        or item.confidence is None
        or percentage(item.confidence) < MINIMUM
    )


def ready(items: tuple[Clause, ...]) -> bool:
    """返回是否已有条款且强制复核项全部完结，非法置信度抛 BAD。"""
    return bool(items) and all(
        not item.line.uncertain
        and item.line.page is not None
        and item.line.bbox is not None
        and (item.confirmed or not individual(item))
        for item in items
    )


def _revise(item: Clause, mode: str, edits: dict[str, str]) -> Clause:
    if mode == "revoke":
        if not item.confirmed:
            raise BusinessError(Code.TENDER)
        return replace(item, confirmed=False)
    if item.line.uncertain or item.line.page is None or item.line.bbox is None:
        raise BusinessError(Code.TENDER)
    if item.isolated:
        if edits:
            raise BusinessError(Code.BAD)
        return replace(item, confirmed=True)
    value = edits.get(item.id, item.text).strip()
    if item.id in edits and (len(value) > 4000 or LOCAL_NOTICE in "".join(value.split())):
        raise BusinessError(Code.BAD)
    if not value or "\x00" in value:
        raise BusinessError(Code.BAD)
    return replace(item, confirmed=True, text=value)


def review(
    items: tuple[Clause, ...], mode: str, ids: tuple[str, ...], edits: dict[str, str]
) -> tuple[tuple[Clause, ...], tuple[str, ...]]:
    """按用户明确选择复核、校正或撤销，返回新快照及接受的编号。越权或混合操作拒绝。"""
    wanted = set(ids)
    if not wanted or len(wanted) != len(ids) or not wanted <= {item.id for item in items}:
        raise BusinessError(Code.BAD)
    if mode not in ("batch", "single", "revoke") or (mode != "batch" and len(ids) != 1):
        raise BusinessError(Code.BAD)
    if edits and (mode != "single" or set(edits) != wanted):
        raise BusinessError(Code.BAD)
    if mode == "batch" and any(item.id in wanted and item.isolated for item in items):
        return items, ()
    changed = []
    result = []
    for item in items:
        if item.id in wanted and not (mode == "batch" and individual(item)):
            updated = _revise(item, mode, edits)
            if updated != item:
                changed.append(item.id)
            item = updated
        result.append(item)
    return tuple(result), tuple(changed)
