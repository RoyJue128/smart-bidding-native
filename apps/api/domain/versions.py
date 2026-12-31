# 正文快照以原始 UTF-8 文本为准。回退复制为新版本，历史永不改写。
# 模型只能写建议区，只有明确人工动作可替换已保存文字。
import re
from dataclasses import replace
from hashlib import sha256

from apps.api.domain.authoring import Section, Snapshot
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.workflow import Stage, States, authorize

MAX_TEXT = 100000
PLACEHOLDER = re.compile(r"【待补充(?:[：:][^】\n]*)?】")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")


def digest(text: str) -> str:
    """输入原始文本，返回字符不变的 SHA256 摘要，非法字符抛 BAD。"""
    if CONTROL.search(text):
        raise BusinessError(Code.BAD)
    return sha256(text.encode()).hexdigest()


def check_version(section: Section, expected: int) -> None:
    """核对当前章节版本，不匹配抛 STALE，无返回。"""
    if type(expected) is not int or expected != section.version:
        raise BusinessError(Code.STALE)


def _save(section: Section, value: str) -> Section:
    if not value.strip() or len(value) > MAX_TEXT or CONTROL.search(value):
        raise BusinessError(Code.BAD)
    return replace(section, version=section.version + 1, human=value, confirmed=False)


def edit(
    section: Section,
    version: int,
    action: str,
    text: str | None,
    paragraph: int | None,
    confirmed: bool,
) -> Section:
    """输入本版章节和一次人工动作，返回下一版。无确认、无段落或旧版拒绝。"""
    check_version(section, version)
    if action == "save":
        if text is None or paragraph is not None or (section.human and not confirmed):
            raise BusinessError(Code.BAD)
        return _save(section, text)
    if action not in ("append", "replace") or text is not None:
        raise BusinessError(Code.BAD)
    parts = [p for p in section.draft.splitlines() if p.strip()]
    if type(paragraph) is not int or not 1 <= paragraph <= len(parts):
        raise BusinessError(Code.BAD)
    selected = parts[paragraph - 1]
    if action == "replace" and not confirmed:
        raise BusinessError(Code.BAD)
    if action == "append" and section.human:
        selected = section.human + "\n" + selected
    return _save(section, selected)


def restore(section: Section, version: int, source: Snapshot) -> Section:
    """输入已授权旧快照，返回追加的新版本，版本或正文摘要不符拒绝。"""
    check_version(section, version)
    if not 1 <= source.version < section.version or source.digest != digest(source.text):
        raise BusinessError(Code.STALE)
    return _save(section, source.text)


def placeholders(text: str) -> tuple[str, ...]:
    """返回正文中按出现顺序排列的缺项标记，不处理草稿。"""
    return tuple(PLACEHOLDER.findall(text))


def after_authoring_change(states: States, number: int) -> States:
    """按已确认大纲或正文变更、章节回退重开本阶段，返回全体下游待核状态。越级抛 STAGE。"""
    authorize(states, number)
    if number not in (3, 4):
        raise BusinessError(Code.STAGE)
    return (*states[: number - 1], Stage.ACTIVE, *(Stage.REVIEW for _ in states[number:]))


def after_restore(states: States) -> States:
    """按章节回退将正文重开，五和六均须复核。未经前置确认抛 STAGE。"""
    return after_authoring_change(states, 4)
