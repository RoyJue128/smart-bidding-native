# 只向已本轮装配的提取器提交同一文档、当前选包范围内的单章片段。
# 远端只接收客户端白名单事实，不接受模型更改原文、锚点、范本或确认结论。
from apps.api.domain.clauses import SECTIONS, TABLES
from apps.api.domain.contracts import percentage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.redaction import local_line
from apps.api.domain.tenders import Candidate, Extractor, Line


def classify(extractor: Extractor | None, lines: tuple[Line, ...]) -> dict[str, Candidate]:
    """按章分发已授权输入并校验引用，返回按本次 ref 绑定的候选。交叉引用等抛 BAD。"""
    if extractor is None:
        return {}
    chapters: dict[str, list[Line]] = {}
    result: dict[str, Candidate] = {}
    for line in lines:
        chapters.setdefault(line.chapter, []).append(line)
    for group in chapters.values():
        allowed = {line.ref for line in group}
        for candidate in extractor.extract(tuple(local_line(line) for line in group)):
            if not isinstance(candidate, Candidate) or candidate.ref not in allowed:
                raise BusinessError(Code.BAD)
            if candidate.table not in TABLES or candidate.section not in SECTIONS:
                raise BusinessError(Code.BAD)
            if candidate.confidence is not None:
                percentage(candidate.confidence)
            if candidate.ref in result and result[candidate.ref] != candidate:
                raise BusinessError(Code.BAD)
            if candidate.table != "templates" or any(
                i.template and i.ref == candidate.ref for i in group
            ):
                result[candidate.ref] = candidate
            else:
                result[candidate.ref] = Candidate(candidate.ref, "metadata", "sec-01", None)
    return result
