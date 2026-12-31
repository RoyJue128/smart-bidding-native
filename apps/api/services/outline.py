# 编排大纲编辑、法定目录延续及阶段三确认，维护章节与版本关联。
# 本机规划只补新节点，不会用模型改名、删除或替代手工正文。
from dataclasses import asdict, dataclass, replace
from uuid import UUID

from apps.api.domain.authoring import Book, Node, Section
from apps.api.domain.coverage import Coverage, coverage, validate
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.tables import rendered
from apps.api.domain.workflow import Actor, advance
from apps.api.services.audit import change
from apps.api.services.author_state import PLAN, Context, active, current, fresh, load, report, save


@dataclass(frozen=True)
class SavedOutline:
    id: int
    revision: int
    coverage: Coverage


def _content(ctx: Context, node: Node, old: Section | None, *, reset: bool) -> Section:
    if node.mode == "text":
        if not old:
            if ctx.tx.section_versions(ctx.matched.project, node.id):
                raise BusinessError(Code.STALE)
            return Section(node.id)
        return Section(old.id, old.version, old.human) if reset else old
    value = rendered(node, ctx.source.tender, ctx.matched, ctx.source.project.title)
    if old and old.human == value:
        return replace(old, confirmed=False) if reset else old
    if old:
        return Section(node.id, old.version + 1, value)
    versions = ctx.tx.section_versions(ctx.matched.project, node.id)
    return Section(node.id, versions[-1].version + 1 if versions else 1, value)


def _sections(ctx: Context, nodes: tuple[Node, ...], *, reset: bool) -> tuple[Section, ...]:
    old = {s.id: s for s in ctx.book.sections} if ctx.book else {}
    before = {n.id: n for n in ctx.book.nodes} if ctx.book else {}
    result = []
    for node in nodes:
        previous = before.get(node.id)
        if previous and previous.mode != node.mode and old[node.id].human:
            raise BusinessError(Code.AUTHORING)
        result.append(_content(ctx, node, old.get(node.id), reset=reset or previous != node))
    return tuple(result)


def _retain(ctx: Context) -> tuple[Node, ...]:
    if not ctx.book:
        return ctx.fixed
    groups: dict[str, list[Node]] = {}
    fixed = {n.id: n for n in ctx.fixed}
    parents = set(fixed)
    scores, assets = set(ctx.scores), set(ctx.assets)
    for node in ctx.book.nodes:
        if node.mandatory:
            # 只延续同一法定锚点上的人工映射，标题与格式仍取本版范本。
            if node.id in fixed:
                fixed[node.id] = replace(
                    fixed[node.id],
                    scores=tuple(s for s in node.scores if s in scores),
                    assets=tuple(a for a in node.assets if a in assets),
                )
            continue
        if node.parent not in parents:
            # 原法定父节点已消失，旧正文不得擅自移挂给另一章。
            raise BusinessError(Code.AUTHORING)
        parents.add(node.id)
        kept = replace(
            node,
            scores=tuple(s for s in node.scores if s in scores),
            assets=tuple(a for a in node.assets if a in assets),
        )
        groups.setdefault(node.parent, []).append(kept)
    return tuple(_walk(tuple(fixed.values()), groups))


def _walk(fixed: tuple[Node, ...], groups: dict[str, list[Node]]) -> list[Node]:
    result = []
    for node in fixed:
        result.append(node)
        for child in groups.get(node.id, []):
            result.append(child)
            result.extend(groups.get(child.id, []))
    return result


def seed(ctx: Context) -> Book:
    """按当前法定来源构造入队快照。不得重复规划有效版本或清空已有正文。"""
    if not ctx.fixed or (ctx.book and fresh(ctx, ctx.book)):
        raise BusinessError(Code.AUTHORING)
    nodes = _retain(ctx)
    validate(nodes, nodes, ctx.fixed, ctx.scores, ctx.assets, True)
    return Book(
        ctx.matched.project,
        ctx.matched.revision,
        ctx.matched.package,
        ctx.basis,
        nodes,
        _sections(ctx, nodes, reset=True),
        PLAN,
    )


def modify(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    nodes: tuple[Node, ...],
    confirmed: bool,
) -> SavedOutline:
    """整树校验并返回当前覆盖报告，错版、非法骨架或删除未确认拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        ctx = load(unit, project, revision, 3)
        book = current(ctx)
        if book.task == PLAN:
            raise BusinessError(Code.JOB)
        validate(book.nodes, nodes, ctx.fixed, ctx.scores, ctx.assets, confirmed)
        updated = replace(book, nodes=nodes, sections=_sections(ctx, nodes, reset=False))
        saved = save(ctx, updated, active(ctx, 3, changed=nodes != book.nodes))
        receipt = {"id": project, "revision": saved.revision}
        receipt.update({f"score/{key}": index for index, key in enumerate(ctx.scores)})
        return receipt

    payload = [revision, [asdict(n) for n in nodes], confirmed]
    result = change(db, actor, request, "保存投标大纲", f"项目/{project}", payload, perform)
    # 重放时按首次保存的锚点顺序复原报告，不混入其后补遗的评分条款。
    scores = tuple(
        key[6:] for key in sorted(result, key=result.__getitem__) if key.startswith("score/")
    )
    fixed = tuple(n for n in nodes if n.mandatory)
    return SavedOutline(project, result["revision"], coverage(nodes, fixed, scores))


def finish(db: Database, actor: Actor, project: int, request: UUID, revision: int) -> Receipt:
    """在当前包去重覆盖、必答和标题门禁均通过后返回下一阶段。未就绪拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        ctx = load(tx, project, revision, 3)
        book = current(ctx)
        if book.task or not report(ctx, book.nodes).ready:
            raise BusinessError(Code.AUTHORING)
        validate(book.nodes, book.nodes, ctx.fixed, ctx.scores, ctx.assets, False)
        states = advance(active(ctx, 3, changed=False), 3, human=True, ready=True)
        saved = save(ctx, book, states)
        return {"id": project, "revision": saved.revision, "stage": 4}

    return change(db, actor, request, "确认投标大纲", f"项目/{project}", revision, perform)
