# 编排人工正文、逐章确认、历史对比与追加式回退。只接收当前组织当前版本。
# 表格和官方范本不开放人工改写，迟到的技能结果不能越过保存版本。
from dataclasses import asdict, dataclass, replace
from uuid import UUID

from apps.api.domain.authoring import Book, Section, Snapshot
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.tables import rendered
from apps.api.domain.versions import after_restore, check_version, digest, edit, restore
from apps.api.domain.workflow import Actor, advance
from apps.api.services.audit import change, scoped
from apps.api.services.author_state import (
    Context,
    active,
    current,
    load,
    pair,
    report,
    save,
    update,
)
from apps.api.services.match_state import evidence


@dataclass(frozen=True)
class Edit:
    version: int
    action: str
    text: str | None = None
    paragraph: int | None = None
    confirmed: bool = False
    source: int | None = None


@dataclass(frozen=True)
class Versions:
    id: str
    revision: int
    versions: tuple[Snapshot, ...]


def opened(ctx: Context) -> Book:
    """按阶段四授权和已确认大纲返回本版，结构不完整或未通过覆盖则拒绝。"""
    book = current(ctx)
    if not report(ctx, book.nodes).ready or not book.nodes or len(book.nodes) != len(book.sections):
        raise BusinessError(Code.AUTHORING)
    return book


def _history(ctx: Context, section: Section) -> tuple[Snapshot, ...]:
    entries = ctx.tx.section_versions(ctx.matched.project, section.id)
    if len(entries) != section.version:
        raise BusinessError(Code.STALE)
    for i, item in enumerate(entries, 1):
        if item.version != i or digest(item.text) != item.digest:
            raise BusinessError(Code.STALE)
    if entries and entries[-1].text != section.human:
        raise BusinessError(Code.STALE)
    return entries


def versions(db: Database, actor: Actor, project: int, revision: int, identifier: str) -> Versions:
    """在本项目内按章节号返回可比较的历史正文，越权、错版拒绝。"""
    with scoped(db, actor) as tx:
        ctx = load(tx, project, revision, 4, lock=False)
        _, section = pair(opened(ctx), identifier)
        return Versions(identifier, revision, _history(ctx, section))


def _apply(ctx: Context, book: Book, identifier: str, write: Edit) -> Section:
    node, section = pair(book, identifier)
    check_version(section, write.version)
    if write.action == "confirm":
        if not write.confirmed or not section.human.strip() or not section.version:
            raise BusinessError(Code.AUTHORING)
        if node.mode != "text" and section.human != rendered(
            node, ctx.source.tender, ctx.matched, ctx.source.project.title
        ):
            raise BusinessError(Code.STALE)
        return replace(section, confirmed=True)
    if node.mode != "text":
        raise BusinessError(Code.BAD)
    if write.action == "restore":
        if not write.confirmed or not write.source or not 1 <= write.source < section.version:
            raise BusinessError(Code.BAD)
        return restore(section, write.version, _history(ctx, section)[write.source - 1])
    if write.action in {"append", "replace"}:
        # 草稿生成与人工采用之间，历史来源可能已撤回或换版。
        for ref in section.history:
            evidence(ctx.source, ref, lock=True)
    return edit(section, write.version, write.action, write.text, write.paragraph, write.confirmed)


def modify(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    identifier: str,
    write: Edit,
) -> Receipt:
    """执行一次显式人工写入并返回项目版与章节版。非法操作、冲突或无授权拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        ctx = load(tx, project, revision, 4)
        book = opened(ctx)
        section = _apply(ctx, book, identifier, write)
        stages = (
            after_restore(ctx.states)
            if write.action == "restore"
            else active(ctx, 4, changed=section.version != write.version)
        )
        saved = save(ctx, update(book, section), stages)
        return {"id": project, "revision": saved.revision, "version": section.version}

    action = {
        "confirm": "确认章节",
        "restore": "回退章节",
        "save": "保存正文",
        "append": "追加草稿",
        "replace": "覆盖正文",
    }
    if write.action not in action:
        raise BusinessError(Code.BAD)
    return change(
        db,
        actor,
        request,
        action[write.action],
        f"项目/{project}/章节/{identifier}",
        [revision, identifier, asdict(write)],
        perform,
    )


def freeze(ctx: Context, book: Book) -> None:
    """复核章节、版本链和确定性表格，无返回。内容漂移或存在在途建议则拒绝。"""
    if book.task:
        raise BusinessError(Code.JOB)
    for node, section in zip(book.nodes, book.sections, strict=True):
        if (
            node.id != section.id
            or not section.confirmed
            or not section.human.strip()
            or not section.version
        ):
            raise BusinessError(Code.AUTHORING)
        if node.mode != "text" and section.human != rendered(
            node, ctx.source.tender, ctx.matched, ctx.source.project.title
        ):
            raise BusinessError(Code.STALE)
        _history(ctx, section)


def finish(db: Database, actor: Actor, project: int, request: UUID, revision: int) -> Receipt:
    """按明确确认冻结本版有序正文及表格，返回阶段五入口。缺确认、版本不符拒绝。"""

    def perform(tx: Transaction) -> Receipt:
        ctx = load(tx, project, revision, 4)
        book = opened(ctx)
        freeze(ctx, book)
        states = advance(active(ctx, 4, changed=False), 4, human=True, ready=True)
        saved = save(ctx, book, states)
        return {"id": project, "revision": saved.revision, "stage": 5}

    return change(db, actor, request, "确认投标正文", f"项目/{project}", revision, perform)
