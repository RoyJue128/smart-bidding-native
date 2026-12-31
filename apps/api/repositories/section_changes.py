# 只验证存储前后的版本差异、目录引用和任务可改字段。
# 大纲覆盖、表格渲染及每次用户确认的业务判定由服务和领域负责。
import re
from dataclasses import replace

from apps.api.domain.authoring import Book, Node, Section
from apps.api.domain.errors import BusinessError, Code

OUTLINE = "outline_plan"
DRAFT = "chapter_draft"
MODES = {
    "text": "narrative",
    "template": "official_template",
    "opening": "deterministic_table",
    "details": "deterministic_table",
    "business": "deterministic_table",
    "technical": "deterministic_table",
    "key": "deterministic_table",
}
MAX_DEPTH = 3
MAX_HISTORY = 3
PLACEHOLDER = re.compile(r"【待补充：[^】]*】")


def _tree(nodes: tuple[Node, ...]) -> None:
    # 列表须为先序，只允许挂在尚未结束的祖先下。父节点未出现、环、重复均拒绝。
    path: list[str] = []
    seen: set[str] = set()
    for node in nodes:
        if not node.id or node.id in seen or node.mode not in MODES:
            raise BusinessError(Code.BAD)
        if node.parent and node.parent not in path:
            raise BusinessError(Code.BAD)
        path = path[: path.index(node.parent) + 1] if node.parent else []
        if len(path) >= MAX_DEPTH:
            raise BusinessError(Code.BAD)
        path.append(node.id)
        seen.add(node.id)


def _version(before: Section | None, after: Section) -> None:
    if after.version == 0 and after.human:
        raise BusinessError(Code.STALE)
    version = before.version if before else 0
    if after.version not in (version, version + 1):
        raise BusinessError(Code.STALE)
    if before and version == after.version and before.human != after.human:
        raise BusinessError(Code.STALE)


def _carry_marks(state: Book, prior: Book | None) -> None:
    # 同版发布由任务白名单校验。换版只有重新规划或节点改动才会清空原建议。
    if prior and state.revision == prior.revision:
        return
    reset = state.task == OUTLINE
    if state.fallback != bool(prior and prior.fallback and not reset):
        raise BusinessError(Code.STALE)
    nodes = {n.id: n for n in prior.nodes} if prior else {}
    marked = {s.id for s in prior.sections if s.fallback} if prior else set()
    retained = {n.id for n in state.nodes if not reset and nodes.get(n.id) == n}
    if {s.id for s in state.sections if s.fallback} != marked & retained:
        raise BusinessError(Code.STALE)


def validate_book(state: Book, prior: Book | None) -> None:
    """按新旧章节集合核对版本和拓扑。合法时无返回，缺章、冲突或版本跳跃拒绝。"""
    if not re.fullmatch("[a-f0-9]{64}", state.basis):
        raise BusinessError(Code.BAD)
    _tree(state.nodes)
    _carry_marks(state, prior)
    old = {s.id: s for s in prior.sections} if prior else {}
    sections = {s.id: s for s in state.sections}
    if len(sections) != len(state.sections) or set(sections) != {n.id for n in state.nodes}:
        raise BusinessError(Code.BAD)
    for node in state.nodes:
        section = sections[node.id]
        _version(old.get(node.id), section)
        if len(section.history) > MAX_HISTORY or (node.mode != "text" and section.draft):
            raise BusinessError(Code.BAD)


def _unchanged(before: Book, after: Book) -> bool:
    return (
        replace(
            before, revision=after.revision, job=after.job, task=after.task, target=after.target
        )
        == after
    )


def validate_task(state: Book, prior: Book | None) -> None:
    """检查新任务输入。只允许空目标的大纲或既有文本章节的草稿，否则抛 STALE。"""
    if state.job is not None:
        raise BusinessError(Code.STALE)
    if state.task == OUTLINE and not state.target:
        return
    if state.task != DRAFT or prior is None or not _unchanged(prior, state):
        raise BusinessError(Code.STALE)
    if not any(n.id == state.target and n.mode == "text" for n in state.nodes):
        raise BusinessError(Code.STALE)


def _plan(before: Book, after: Book) -> None:
    old = {node.id for node in before.nodes}
    if tuple(node for node in after.nodes if node.id in old) != before.nodes:
        raise BusinessError(Code.STALE)
    current = {section.id: section for section in after.sections}
    if any(current.get(section.id) != section for section in before.sections):
        raise BusinessError(Code.STALE)
    for node in after.nodes:
        if node.id not in old and (
            not node.parent
            or node.mode != "text"
            or node.mandatory
            or node.anchor
            or current[node.id] != Section(node.id)
        ):
            raise BusinessError(Code.STALE)


def _draft(before: Book, after: Book) -> None:
    if before.fallback != after.fallback or before.nodes != after.nodes:
        raise BusinessError(Code.STALE)
    if len(before.sections) != len(after.sections) or not any(
        n.id == before.target and n.mode == "text" for n in before.nodes
    ):
        raise BusinessError(Code.STALE)
    for old, new in zip(before.sections, after.sections, strict=True):
        if old.id == before.target:
            old = replace(
                old, draft=new.draft, history=new.history, hints=new.hints, fallback=new.fallback
            )
        if old != new:
            raise BusinessError(Code.STALE)


def validate_publish(before: Book | None, after: Book) -> None:
    """输入领取时和交付时快照，核对作业身份及可变范围。越界或旧任务抛 STALE。"""
    if not before or not before.job or after.job != before.job or after.target or after.task:
        raise BusinessError(Code.STALE)
    if (
        before.project != after.project
        or before.basis != after.basis
        or before.revision != after.revision
        or before.package != after.package
    ):
        raise BusinessError(Code.STALE)
    if before.task == OUTLINE:
        _plan(before, after)
    elif before.task == DRAFT:
        _draft(before, after)
    else:
        raise BusinessError(Code.STALE)
