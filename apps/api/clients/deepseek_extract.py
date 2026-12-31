# 将本次选包后的单章片段映射到临时代号，允许模型为本机未分类但有明确约束的行推荐分类。
# 不改写条款、删除规则结果、提高置信度、处理官方范本或授予确认权限。
import re
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import partial
from itertools import batched
from uuid import uuid4

from apps.api.clients.deepseek_guard import file_directive
from apps.api.clients.deepseek_terms import MEASURE, extract_terms
from apps.api.clients.deepseek_wire import Calls, decode
from apps.api.clients.offline import chapter_facts
from apps.api.domain.clauses import SECTIONS
from apps.api.domain.contracts import percentage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Candidate, Line

MAX_FACTS = 128
MAX_BYTES = 64 * 1024
_SKILL = "tender-clause-extract"
_OPEN = "unclassified"
_TABLES = ("metadata", "qualification", "scoring", "supply")
_OFFICIAL = re.compile(r"第(?:六|0?6)章|投标文件(?:格式|范本)")
_RULE = frozenset(
    "必须 须 应当 应 不得 禁止 严禁 允许 不能 不可以 无需 至少 不允许 需要 要求 不接受 "
    "不应 不需要 不必 未提供 不符合 不予 否决 不可 仅限 不具备 不满足 未按".split()
)
_PROMPT = (
    '按每行topics的顺序辨别前提、义务、否定、方向及期限。只返回 {"candidates":[...]}。'
    '已分类行按证据选择，格式 {"ref":"本批代号","cue":"原类别","confidence":"70.00"}，'
    "置信百分数为最多两位小数的字符串。不得改写类别。"
    '仅unclassified可建议新分类，格式 {"ref":"本批代号","table":"metadata","section":"sec-07"}。'
    "仅限metadata、qualification、scoring、supply。板块依次为基本事项、红线、资格、"
    "评分、参数、供货、合同、报价、保证金与有效期、兼容、服务、范本。"
    "新分类不提供置信度，不能裁定红线或填写范本。引用不可重复，缺依据省略。"
)


@dataclass(frozen=True)
class _Fact:
    ref: str
    cue: str
    terms: tuple[str, ...]
    source: Candidate | None


def _facts(lines: tuple[Line, ...]) -> list[_Fact]:
    known = {candidate.ref: (cue.value, candidate) for cue, candidate in chapter_facts(lines)}
    result = []
    for line in lines:
        if file_directive(line.text) or file_directive(line.chapter):
            raise BusinessError(Code.BAD)
        if line.template or line.fields or line.action == "delete":
            continue
        if _OFFICIAL.search("".join(line.chapter.split())):
            continue
        terms = extract_terms(line.text)
        cue, source = known.get(line.ref, (_OPEN, None))
        if (
            source is None
            and not _RULE.intersection(terms)
            and not any(MEASURE.fullmatch(t) for t in terms)
        ):
            continue
        result.append(_Fact(line.ref, cue, terms, source))
    return result


def _candidate(row: dict[str, object], fact: _Fact) -> Candidate | None:
    if fact.source is None and set(row) == {"ref", "table", "section"}:
        table, section = row["table"], row["section"]
        if not isinstance(table, str) or table not in _TABLES:
            raise BusinessError(Code.BAD)
        if not isinstance(section, str) or section not in SECTIONS:
            raise BusinessError(Code.BAD)
        return Candidate(fact.ref, table, section, None)
    if set(row) != {"ref", "cue", "confidence"} or row["cue"] != fact.cue:
        raise BusinessError(Code.BAD)
    if type(row["confidence"]) is not str:
        raise BusinessError(Code.BAD)
    proposed = percentage(row["confidence"])
    # 仅回显未分类代号不产生新分类，缺乏定位依据的原候选仍为待核。
    if fact.source is None or fact.source.confidence is None:
        return fact.source
    limit = min(Decimal(fact.source.confidence), proposed)
    return replace(fact.source, confidence=format(limit, ".2f"))


def _parse(raw: bytes, available: dict[str, _Fact]) -> tuple[Candidate, ...]:
    if len(raw) > MAX_BYTES:
        raise BusinessError(Code.BAD)
    payload = decode(raw)
    rows = payload.get("candidates")
    if set(payload) != {"candidates"} or not isinstance(rows, list) or len(rows) > len(available):
        raise BusinessError(Code.BAD)
    result = []
    for row in rows:
        if type(row) is not dict or type(row.get("ref")) is not str:
            raise BusinessError(Code.BAD)
        fact = available.pop(row["ref"], None)
        if fact is None:
            raise BusinessError(Code.BAD)
        candidate = _candidate(row, fact)
        if candidate is not None:
            result.append(candidate)
    # 省略本机已识别的线索不能把低置信度或冲突恢复成高置信。
    result.extend(item.source for item in available.values() if item.source is not None)
    return tuple(result)


def extract(calls: Calls, lines: tuple[Line, ...]) -> tuple[Candidate, ...]:
    """从单章授权要点恢复候选引用。越权、跨批或返回异常抛业务错误。"""
    result: list[Candidate] = []
    for batch, rows in enumerate(batched(_facts(lines), MAX_FACTS), 1):
        available = {uuid4().hex: item for item in rows}
        payload = [
            {"ref": ref, "cue": item.cue, "topics": item.terms} for ref, item in available.items()
        ]
        result.extend(
            calls.run(
                _SKILL, _PROMPT, {"facts": payload}, partial(_parse, available=available), batch
            )
        )
    return tuple(result)
