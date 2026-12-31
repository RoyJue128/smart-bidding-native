# 只从同组织当前快照投影六表、差异与锚点。不公开对象键、私桶路径和文件摘要。
# 预览以原始文件和当前账号生成，耗时操作后复核快照和绑定。
from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha256

from apps.api.domain.clauses import LOCAL_NOTICE, TABLES
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database
from apps.api.domain.tenders import Clause, Document, Package, Tender
from apps.api.domain.workflow import Actor, States, authorize
from apps.api.services.access import file_binding
from apps.api.services.audit import scoped
from apps.api.services.tender_state import Inputs, port, snapshot


@dataclass(frozen=True)
class Bounds:
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class Row:
    id: str
    anchorId: str
    document: int
    chapter: str
    number: str
    page: int | None
    bbox: Bounds | None
    uncertain: bool
    package: str
    table: str
    section: str
    confidence: str | None
    risk: str
    critical: bool
    star: bool
    source: str
    text: str
    original: str
    confirmed: bool
    template: str
    fields: tuple[str, ...]
    isolated: bool = False
    fallback: bool = False


@dataclass(frozen=True)
class Difference:
    action: str
    before: Row | None
    after: Row | None


@dataclass(frozen=True)
class Overview:
    id: int
    revision: int
    status: str
    job: int | None
    packages: tuple[Package, ...]
    package: str
    tenderCode: str
    maxBidLimitWan: str | None
    states: States
    tables: dict[str, list[Row]]
    changes: tuple[Difference, ...]


@dataclass(frozen=True)
class Highlight:
    anchorId: str
    revision: int
    page: int
    bbox: Bounds
    imageBase64: str


def _row(state: Tender, item: Clause) -> Row:
    line = item.line
    if not state.package or line.package not in ("", state.package):
        raise BusinessError(Code.DENIED)
    box = Bounds(*line.bbox) if line.bbox else None
    return Row(
        item.id,
        item.id,
        item.document,
        "" if item.isolated else line.chapter,
        "" if item.isolated else line.number,
        line.page,
        box,
        line.uncertain,
        line.package,
        item.table,
        item.section,
        item.confidence,
        item.risk,
        item.critical,
        item.star,
        item.source,
        LOCAL_NOTICE if item.isolated else item.text,
        LOCAL_NOTICE if item.isolated else line.text,
        item.confirmed,
        "" if item.isolated else line.template,
        () if item.isolated else line.fields,
        item.isolated,
        item.fallback,
    )


def overview(db: Database, actor: Actor, project: int, revision: int) -> Overview:
    """读取指定项目当前版六表和未决差异，旧版、未授权包或跨组织拒绝。"""
    with scoped(db, actor) as unit:
        current, state = snapshot(port(unit), project, revision, lock=False)
        if state.clauses or state.changes:
            authorize(current.states, 1)
        tables: dict[str, list[Row]] = {table: [] for table in TABLES}
        for item in state.clauses:
            tables[item.table].append(_row(state, item))
        changes = tuple(
            Difference(
                d.action,
                _row(state, d.before) if d.before else None,
                _row(state, d.after) if d.after else None,
            )
            for d in state.changes
        )
        return Overview(
            project,
            revision,
            state.status,
            state.job,
            state.packages,
            state.package,
            state.tender_code,
            state.max_bid_limit_wan,
            current.states,
            tables,
            changes,
        )


def _anchor(
    db: Database, actor: Actor, project: int, revision: int, anchor: str
) -> tuple[Document, Row]:
    with scoped(db, actor) as unit:
        current, state = snapshot(port(unit), project, revision, lock=False)
        authorize(current.states, 1)
        matches = [item for item in state.clauses if item.id == anchor]
        matches.extend(
            item
            for d in state.changes
            for item in (d.before, d.after)
            if item and item.id == anchor
        )
        if not matches or any(
            item.line != matches[0].line or item.document != matches[0].document for item in matches
        ):
            raise BusinessError(Code.DENIED)
        row = _row(state, matches[0])
        docs = [doc for doc in state.documents if doc.id == row.document]
        if (
            row.uncertain
            or len(docs) != 1
            or not row.page
            or not 1 <= row.page <= docs[0].pages
            or not row.bbox
        ):
            raise BusinessError(Code.TENDER)
        return docs[0], row


def preview(
    db: Database, actor: Actor, inputs: Inputs, project: int, revision: int, anchor: str
) -> Highlight:
    """按有权访问的版本和锚点返回含本人水印的单页。文件或归属变化、定位缺失时拒绝。"""
    doc, row = _anchor(db, actor, project, revision, anchor)
    if not row.page or not row.bbox or inputs.documents is None or not actor.alias.strip():
        raise BusinessError(Code.OFFLINE)
    binding = file_binding(db, actor, doc.file_id, doc.file_revision)
    content = inputs.storage.read(actor, *binding)
    if sha256(content).hexdigest() != doc.digest:
        raise BusinessError(Code.STALE)
    data = inputs.documents.preview(content, doc.mime, row.page, actor.alias)
    if not isinstance(data, bytes) or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BusinessError(Code.OFFLINE)
    if file_binding(db, actor, doc.file_id, doc.file_revision) != binding:
        raise BusinessError(Code.STALE)
    if _anchor(db, actor, project, revision, anchor) != (doc, row):
        raise BusinessError(Code.STALE)
    return Highlight(anchor, revision, row.page, row.bbox, b64encode(data).decode("ascii"))
