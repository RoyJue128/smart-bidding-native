# 按当前组织投影资料摘要、详情和每页水印。只返回公开字段。
# 不接受对象路径，不展示原始提取文本、来源凭据和未清洗的历史片段。
import base64
from dataclasses import dataclass

from apps.api.domain.certificates import low, warnings
from apps.api.domain.clean_blocks import eligible
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Block, Entry, Rules
from apps.api.domain.records import Database
from apps.api.domain.workflow import Actor
from apps.api.services.access import file_binding
from apps.api.services.audit import scoped
from apps.api.services.catalog import Tools, library, today, version


@dataclass(frozen=True)
class Field:
    name: str
    value: str
    confidence: str
    page: int
    low: bool


@dataclass(frozen=True)
class Detail:
    id: int
    revision: int
    title: str
    status: str
    job: int | None
    pages: int


@dataclass(frozen=True)
class Asset(Detail):
    category: str
    fields: tuple[Field, ...]
    risk: str
    missing: tuple[str, ...]
    expiry: str | None


@dataclass(frozen=True)
class Bid(Detail):
    source: str
    outcome: str
    bidCode: str
    submittedAt: str | None
    sanitized: bool
    blocks: tuple[Block, ...]


@dataclass(frozen=True)
class Stats:
    total: int
    warnings: int
    won: int
    submitted: int
    lost: int


@dataclass(frozen=True)
class Page[T]:
    items: list[T]
    stats: Stats


@dataclass(frozen=True)
class Image:
    id: int
    revision: int
    page: int
    imageBase64: str


def _asset(item: Entry, rules: Rules) -> Asset:
    if item.kind != "asset":
        raise BusinessError(Code.DENIED)
    fields = tuple(
        Field(f.name, f.value, f.confidence, f.page, low(f.confidence)) for f in item.fields
    )
    return Asset(
        item.id,
        item.revision,
        item.title,
        item.status,
        item.job,
        item.pages,
        item.category,
        fields,
        *warnings(item, rules, today()),
    )


def _bid(item: Entry) -> Bid:
    if item.kind != "history":
        raise BusinessError(Code.DENIED)
    return Bid(
        item.id,
        item.revision,
        item.title,
        item.status,
        item.job,
        item.pages,
        item.source,
        item.outcome,
        item.bid_code,
        item.submitted_at,
        item.sanitized,
        item.blocks if eligible(item) else (),
    )


def assets(db: Database, actor: Actor, keyword: str, category: str) -> Page[Asset]:
    """按成员、关键词和分类返回企业资料及全库预警统计。成员失效或错库抛业务异常。"""
    with scoped(db, actor) as unit:
        tx = library(unit)
        rules = tx.rules()
        items = [_asset(item, rules) for item in tx.entries("asset")]
    stats = Stats(len(items), sum(item.risk != "valid" for item in items), 0, 0, 0)
    term = keyword.strip().casefold()
    matches = [
        item
        for item in items
        if category in ("all", item.category)
        and (term in item.title.casefold() or any(term in f.value.casefold() for f in item.fields))
    ]
    return Page(matches, stats)


def history(db: Database, actor: Actor, keyword: str, source: str, outcome: str) -> Page[Bid]:
    """按成员、关键词、来源和结果返回历史库及统计，成员失效或错库拒绝。"""
    with scoped(db, actor) as unit:
        items = [_bid(item) for item in library(unit).entries("history")]
    results = [item.outcome for item in items]
    stats = Stats(
        len(items), 0, results.count("won"), results.count("submitted"), results.count("lost")
    )
    term = keyword.strip().casefold()
    return Page(
        [
            item
            for item in items
            if source in ("all", item.source)
            and outcome in ("all", item.outcome)
            and term in (item.title + " " + item.bidCode).casefold()
        ],
        stats,
    )


def asset(db: Database, actor: Actor, identifier: int) -> Asset:
    """按成员及资料号取有效摘要和今日预警。跨组织、已删除或失效拒绝。"""
    with scoped(db, actor) as unit:
        tx = library(unit)
        return _asset(tx.entry("asset", identifier), tx.rules())


def bid(db: Database, actor: Actor, identifier: int) -> Bid:
    """按成员及历史号取摘要和已清洗积木块。跨组织、已删除或失效拒绝。"""
    with scoped(db, actor) as tx:
        return _bid(library(tx).entry("history", identifier))


def preview(
    db: Database, actor: Actor, tools: Tools, kind: str, identifier: int, revision: int, page: int
) -> Image:
    """按库、当前版本和页号取账号水印 PNG。无权、版本失效、未就绪或非法页拒绝。"""
    with scoped(db, actor) as tx:
        item = version(library(tx), kind, identifier, revision)
    if not 1 <= page <= item.pages:
        raise BusinessError(Code.BAD)
    if tools.documents is None or not actor.alias.strip():
        raise BusinessError(Code.OFFLINE)
    binding = file_binding(db, actor, item.file_id, item.file_revision)
    content = tools.storage.read(actor, *binding)
    image = tools.documents.preview(content, item.mime, page, actor.alias)
    if not isinstance(image, bytes) or not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BusinessError(Code.OFFLINE)
    if file_binding(db, actor, item.file_id, item.file_revision) != binding:
        raise BusinessError(Code.STALE)
    with scoped(db, actor) as tx:
        current = version(library(tx), kind, identifier, revision)
        if current != item:
            raise BusinessError(Code.STALE)
    return Image(identifier, revision, page, base64.b64encode(image).decode("ascii"))
