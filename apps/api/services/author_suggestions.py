# 按本次任务分别生成规划或单章建议。只接受已授权来源与已核验的回执。
# 保留人工正文和仍有效的独立草稿，建议及复核提示不参与确定性核算。
from dataclasses import replace

from apps.api.domain import skill_points
from apps.api.domain.authoring import Author, Book
from apps.api.domain.coverage import validate
from apps.api.domain.library import Entry
from apps.api.domain.matches import Evidence
from apps.api.domain.planning import combine, mapping
from apps.api.domain.tenders import Tender
from apps.api.domain.writing import brief, inspect_draft, suggestion
from apps.api.services.author_state import Context, pair, update
from apps.api.services.library_lease import LeaseWatch
from apps.api.services.skill_calls import Writing


def plan(ctx: Context, book: Book, author: Author, tender: Tender, watch: LeaseWatch) -> Book:
    """只在本轮骨架下插入已验证候选。旧版、映射或覆盖违规抛业务异常。"""
    scope = mapping(book, tender, ctx.matched, ctx.assets)
    watch.check()
    if isinstance(author, Writing):
        author = replace(author, points=skill_points.plan(book, tender, scope))
    items = author.plan(scope.roots, scope.scores)
    updated = combine(book, scope, items)
    validate(updated.nodes, updated.nodes, ctx.fixed, ctx.scores, ctx.assets, True)
    return replace(updated, fallback=isinstance(author, Writing) and author.run.recovery.used(1))


def draft(
    ctx: Context,
    book: Book,
    author: Author,
    tender: Tender,
    history: tuple[Evidence, ...],
    entries: dict[int, Entry],
    watch: LeaseWatch,
) -> Book:
    """向目标章单独写建议和提示。无据数字、错误位置或不完整回执仍拒绝。"""
    node, section = pair(book, book.target)
    info = brief(node, ctx.matched, history)
    if isinstance(author, Writing):
        points = skill_points.chapter(node, tender, ctx.matched, entries)
        info = replace(info, scores=tuple(p.ref for p in points if p.kind == "requirement"))
        author = replace(author, points=points, draft_fallback=True)
    watch.check()
    value, issues = inspect_draft(
        author.draft(info), info, tender, node=node if isinstance(author, Writing) else None
    )
    watch.check()
    if isinstance(author, Writing) and author.run.recovery.used(author.part) and section.draft:
        # 本次起草未取得模型建议，禁止拿通用文案覆盖上一份草稿和它的来源、提示。
        return update(book, replace(section, fallback=True))
    hints = author.scan(issues) if issues else ()
    result = suggestion(section, value, history, issues, hints)
    fallback = isinstance(author, Writing) and author.run.recovery.used(author.part)
    return update(book, replace(result, fallback=fallback))
