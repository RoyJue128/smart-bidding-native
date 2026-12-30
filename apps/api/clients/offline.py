# 统一导出本机条款提取、缺口建议、大纲正文和终审简报适配器，提取仅限授权选包后的单章。
# 不跨调用保存引用，不处理文件、外发、风险裁定、补遗生效或人工确认。
import re
from collections import Counter
from dataclasses import replace
from decimal import ROUND_DOWN, Decimal

from apps.api.clients.authoring import OfflineAuthor as OfflineAuthor
from apps.api.clients.matching_advice import OfflineAdvisor as OfflineAdvisor
from apps.api.clients.review_brief import OfflineReviewer as OfflineReviewer
from apps.api.clients.tender_cues import ROUTES, Cue, detect
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Candidate, Line

_REF = re.compile(r"[1-9][0-9]*")
_SCORE = re.compile(r"(?:0(?:\.[0-9]{1,24})?|1(?:\.0{1,24})?)")
_ACTIONS = ("", "add", "replace", "delete")
_SINGLE_VALUE = {Cue.LIMIT, Cue.BOND, Cue.VALIDITY}
_HUNDRED = Decimal(100)
_PRECISION = Decimal("0.01")
# 单线索命中只是复核提示，未用真实模型或标注集校准，始终在批量确认阈值以下。
_LOCAL_CAP = Decimal("80.00")


def _check_line(line: Line) -> None:
    if type(line) is not Line:
        raise BusinessError(Code.BAD)
    strings = (line.ref, line.package, line.chapter, line.number, line.text, line.target)
    if not all(type(value) is str for value in strings) or not _REF.fullmatch(line.ref):
        raise BusinessError(Code.BAD)
    if line.action not in _ACTIONS or type(line.uncertain) is not bool:
        raise BusinessError(Code.BAD)
    if line.confidence is not None and (
        type(line.confidence) is not str or not _SCORE.fullmatch(line.confidence)
    ):
        raise BusinessError(Code.BAD)


def _check_scope(lines: tuple[Line, ...]) -> None:
    if type(lines) is not tuple:
        raise BusinessError(Code.BAD)
    refs: set[str] = set()
    packages: set[str] = set()
    chapters: set[str] = set()
    for line in lines:
        _check_line(line)
        if line.ref in refs:
            raise BusinessError(Code.BAD)
        refs.add(line.ref)
        chapters.add(line.chapter)
        if line.package:
            packages.add(line.package)
    if len(packages) > 1 or len(chapters) > 1:
        raise BusinessError(Code.BAD)


def _located(line: Line) -> bool:
    if line.uncertain or not line.chapter.strip() or not line.number.strip():
        return False
    if type(line.page) is not int or line.page < 1:
        return False
    box = line.bbox
    if type(box) is not tuple or len(box) != 4:
        return False
    if not all(type(value) in (int, float) for value in box):
        return False
    left, top, right, bottom = box
    return 0 <= left < right <= 1 and 0 <= top < bottom <= 1


def _confidence(line: Line, explicit: bool) -> str | None:
    if not explicit or not _located(line) or line.confidence is None:
        return None
    if line.action == "replace" and not line.target.strip():
        return None
    if line.target and line.action != "replace":
        return None
    # 文字识别质量只降低置信度，不是条款判断的可靠性证明。
    score = min(Decimal(line.confidence) * _HUNDRED, _LOCAL_CAP)
    return format(score.quantize(_PRECISION, rounding=ROUND_DOWN), "f")


def chapter_facts(lines: tuple[Line, ...]) -> tuple[tuple[Cue, Candidate], ...]:
    """输入单章、有序、同文档的片段，返回枚举线索与本地候选。跨包或引用异常抛 BAD。"""
    _check_scope(lines)
    result = []
    for line in lines:
        if line.template or line.fields or line.action == "delete":
            continue
        match = detect(line.chapter, line.text)
        if match is None:
            continue
        cue, explicit = match
        table, section = ROUTES[cue]
        candidate = Candidate(line.ref, table, section, _confidence(line, explicit))
        result.append((cue, candidate))
    # 同一个包的单值约束出现多条来源时，保留所有锚点，交给后端核对是否冲突。
    occurrences = Counter(cue for cue, _ in result if cue in _SINGLE_VALUE)
    return tuple(
        (cue, replace(item, confidence=None) if occurrences[cue] > 1 else item)
        for cue, item in result
    )


class OfflineExtractor:
    def extract(self, lines: tuple[Line, ...]) -> tuple[Candidate, ...]:
        """输入选包后单章原文，仅返回该批原始引用的候选，范围或格式无效抛 BAD。"""
        return tuple(candidate for _, candidate in chapter_facts(lines))
