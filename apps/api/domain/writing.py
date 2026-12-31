# 将本章有效证据转成脱敏类别，定位缺项与试运行口径冲突。
# 不调用技能，不把清洗历史作为现项目事实，不写入人工正文。
import re
from dataclasses import replace

from apps.api.domain.authoring import Brief, Issue, Node, Section
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.grounding import checked_text, unsupported, without_numbering
from apps.api.domain.matches import Evidence, Matching
from apps.api.domain.planning import category
from apps.api.domain.tenders import Tender
from apps.api.domain.versions import CONTROL, placeholders

_MAX_DRAFT = 4000
_MAX_HINT = 200
_UNSUPPORTED = re.compile(r"[<>|｜]|https?://")
_TERM = re.compile(r"试运行[^。；\n]{0,32}?([一二两三四五六七八九十百0-9]+)\s*个?月")
# 只统一月数的比较键，保留原条款、单位及定位信息供人工复核。
_MONTH_DIGITS = str.maketrans("一二两三四五六七八九", "1223456789")


def _aliases(prefix: str, size: int) -> tuple[str, ...]:
    return tuple(f"{prefix}{i + 1}" for i in range(size))


def brief(node: Node, matched: Matching, history: tuple[Evidence, ...]) -> Brief:
    """输入已授权文字章和至多三个清洗引用，返回本章代号与事实类型，越界拒绝。"""
    if node.mode != "text" or len(history) > 3 or any(e.kind != "history" for e in history):
        raise BusinessError(Code.BAD)
    ids = {(e.id, e.revision) for e in node.assets}
    facts = [m.purpose for m in matched.materials if (m.id, m.revision) in ids]
    topic = category(node.title)
    if topic == "technical":
        facts.extend(p.key for p in matched.offer.parameters)
    return Brief(
        topic,
        _aliases("s", len(node.scores)),
        _aliases("a", len(node.assets)),
        tuple(dict.fromkeys(facts)),
        _aliases("h", len(history)),
    )


def _safe(text: str, limit: int) -> bool:
    return (
        type(text) is str
        and bool(text.strip())
        and len(text) <= limit
        and not CONTROL.search(text)
        and not _UNSUPPORTED.search(text)
        and not _TERM.search(text)
        and not unsupported(text)
    )


def inspect_draft(
    raw: str, info: Brief, tender: Tender, *, node: Node | None = None
) -> tuple[str, tuple[Issue, ...]]:
    """核验技能返回文字并定位缺项与冲突，非法数字或指令型输出拒绝。"""
    if type(raw) is not str or len(raw) > _MAX_DRAFT or CONTROL.search(raw):
        raise BusinessError(Code.BAD)
    if not _safe(checked_text(raw, tender, node), _MAX_DRAFT):
        raise BusinessError(Code.BAD)
    value = raw
    if not info.facts and not placeholders(value):
        value += "\n【待补充：本章有效材料】"
    kinds = ["missing" for _ in placeholders(value)]
    terms = {
        months.translate(_MONTH_DIGITS)
        for item in tender.clauses
        for months in _TERM.findall(item.text.replace("**", "").replace(chr(96), ""))
    }
    if len(terms) > 1:
        kinds.append("conflict")
        value += "\n【待补充：试运行期限存在不同口径，请人工核对】"
    if len(value) > _MAX_DRAFT:
        raise BusinessError(Code.BAD)
    return value, tuple(Issue(kind, f"p{i}") for i, kind in enumerate(kinds, 1))


def suggestion(
    section: Section,
    text: str,
    history: tuple[Evidence, ...],
    issues: tuple[Issue, ...],
    hints: tuple[str, ...],
) -> Section:
    """校验提示条数和内容，返回只更新建议区的章节。位置代号泄露或条数不符拒绝。"""
    if (
        type(hints) is not tuple
        or len(hints) != len(issues)
        or any(
            type(h) is not str or len(h) > _MAX_HINT or not _safe(without_numbering(h), _MAX_HINT)
            for h in hints
        )
    ):
        raise BusinessError(Code.BAD)
    return replace(section, draft=text, history=history, hints=hints)
