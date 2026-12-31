# 按明确条号、标包和补遗动作计算差异，临时片段序号绝不参与跨文档匹配。
# 存疑时保留完整旧版，全部差异明确后才切换，不替代人工确认。
import re
from collections import Counter
from dataclasses import replace
from datetime import datetime

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Clause, Delta

ACTIONS = ("replace", "add", "delete")
_CHAPTER = re.compile(r"第[零〇一二三四五六七八九十百两0-9]+章")
_TITLES = {
    "",
    "招标公告",
    "投标人须知",
    "评标办法",
    "合同条款及格式",
    "供货要求",
    "技术规范书",
    "投标文件格式",
}


def can_upload(deadline: datetime | None, now: datetime) -> bool:
    """按开标时刻和当前带时区时刻返回能否补传，时间缺失或无时区一律拒绝。"""
    return bool(deadline and deadline.tzinfo and now.tzinfo and now < deadline)


def _heading(item: Clause) -> bool:
    # 解析器把同一章节号传给后续正文。只有整行是已知结构标题才排除，不能按行序跳过。
    line = item.line
    if any(
        (
            line.action,
            line.target,
            line.number,
            line.is_table,
            line.template,
            line.fields,
            line.uncertain,
        )
    ):
        return False
    text = "".join(line.text.split())
    match = _CHAPTER.match(text)
    return bool(match and match[0] == line.chapter and text[match.end() :] in _TITLES)


def _compare(original: tuple[Clause, ...], item: Clause) -> Delta | None:
    if item.isolated:
        return Delta("uncertain", None, item)
    # 回退只影响候选来源，纯结构标题不占用人工核对项。硬扫命中仍按条款处理。
    if not (item.critical or item.star) and _heading(item):
        return None
    line = item.line
    pending = Delta("uncertain", None, item)
    if item.fallback or line.uncertain or line.action not in ACTIONS:
        return pending
    if line.action == "add":
        return Delta("add", None, item) if line.number.strip() else pending
    if not line.target.strip():
        return pending
    targets = [
        old
        for old in original
        if old.line.number.strip() == line.target.strip() and old.line.package == line.package
    ]
    if len(targets) != 1 or targets[0].line.uncertain or targets[0].isolated:
        return pending
    old = targets[0]
    if line.action == "replace" and old.line.text.strip() == line.text.strip():
        return None
    return Delta(line.action, old, item)


def diff(original: tuple[Clause, ...], incoming: tuple[Clause, ...]) -> tuple[Delta, ...]:
    """按授权原版及补遗条款返回去重差异。多个动作争用同一条款时均待人工匹配。"""
    changes = [d for item in incoming if (d := _compare(original, item)) is not None]
    counts = Counter(d.before.id for d in changes if d.before)
    return tuple(
        Delta("uncertain", None, d.after) if d.before and counts[d.before.id] > 1 else d
        for d in changes
    )


def apply_changes(original: tuple[Clause, ...], changes: tuple[Delta, ...]) -> tuple[Clause, ...]:
    """输入原条款及差异，返回保留无关确认的新版。待核时原样返回，非法动作拒绝。"""
    if any(d.action == "uncertain" for d in changes):
        return original
    replacements: dict[str, Clause | None] = {}
    additions: list[Clause] = []
    for change in changes:
        if change.after is None or change.action not in ACTIONS:
            raise BusinessError(Code.BAD)
        item = replace(change.after, confirmed=False)
        if change.action == "add":
            additions.append(item)
            continue
        if change.before is None or change.before.id in replacements:
            raise BusinessError(Code.TENDER)
        replacements[change.before.id] = None if change.action == "delete" else item
    kept = [replacements.get(item.id, item) for item in original]
    return tuple(item for item in kept if item is not None) + tuple(additions)


def resolve(
    original: tuple[Clause, ...],
    changes: tuple[Delta, ...],
    anchor: str,
    action: str,
    target: str | None,
) -> tuple[Delta, ...]:
    """按当前补遗锚点与人工指定的原条款返回修正差异，未知锚点或重复目标拒绝。"""
    found = [d for d in changes if d.action == "uncertain" and d.after and d.after.id == anchor]
    if len(found) != 1 or action not in ACTIONS:
        raise BusinessError(Code.TENDER)
    selected = found[0]
    if (
        not selected.after
        or selected.after.line.uncertain
        or selected.after.line.page is None
        or selected.after.line.bbox is None
    ):
        raise BusinessError(Code.TENDER)
    prior = next((item for item in original if item.id == target), None)
    if action == "add":
        if target is not None:
            raise BusinessError(Code.BAD)
    elif prior is None or any(d.before == prior for d in changes):
        raise BusinessError(Code.TENDER)
    result = Delta(action, prior, selected.after)
    return tuple(result if d == selected else d for d in changes)
