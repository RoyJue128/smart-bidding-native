# 只从当前组织与已绑定的有效资料读取原件，逐页交付文档适配器。
# 对成品同样核对组织、文件大小及内容摘要。绝不把私桶键传给浏览器或排版器。
from dataclasses import dataclass
from hashlib import sha256

from apps.api.domain.authoring import Book
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Artifact, Attachment, Original
from apps.api.domain.library import Entry, Storage
from apps.api.domain.workflow import Actor, check_object
from apps.api.services.access import bound_file
from apps.api.services.author_state import Context
from apps.api.services.match_state import evidence
from apps.api.services.uploads import EXTENSIONS, MAX_DOCUMENT, PDF, WORD


@dataclass(frozen=True)
class Source:
    section: str
    asset: int
    revision: int
    file: int
    version: int
    mime: str
    pages: int
    key: str


def _include(entry: Entry, purpose: str) -> bool:
    if purpose in ("certificate", "contract") or entry.category == "qualification":
        return True
    values = (entry.title, *(f.value for f in entry.fields))
    return any("检测报告" in s or "检验报告" in s for s in values)


def bindings(ctx: Context, book: Book, *, lock: bool) -> tuple[Source, ...]:
    """按章及绑定顺序返回扫描件来源。重复引用同一原件只插一次，失效或缺页拒绝。"""
    result = []
    uses = {m.id: m.purpose for m in ctx.matched.materials}
    for node in sorted(book.nodes, key=lambda n: n.mode != "template"):
        seen = set[int]()
        for ref in node.assets:
            if ref.kind != "asset" or ref.id not in uses:
                raise BusinessError(Code.DENIED)
            entry = evidence(ctx.source, ref, lock=lock)
            if entry.id in seen or not _include(entry, uses[entry.id]):
                continue
            seen.add(entry.id)
            if entry.mime not in EXTENSIONS or not 1 <= entry.pages <= 2000:
                raise BusinessError(Code.LAYOUT)
            _, key = bound_file(ctx.tx, entry.file_id, entry.file_revision)
            result.append(
                Source(
                    node.id,
                    entry.id,
                    entry.revision,
                    entry.file_id,
                    entry.file_revision,
                    entry.mime,
                    entry.pages,
                    key,
                )
            )
    return tuple(result)


def originals(storage: Storage, actor: Actor, sources: tuple[Source, ...]) -> tuple[Original, ...]:
    """在事务外读取完整原件，逐页绑定文件版本与摘要。超限或空文件抛业务错误。"""
    result = []
    cache: dict[str, tuple[bytes, str]] = {}
    for item in sources:
        check_object(actor, actor.org, item.key)
        if item.key not in cache:
            data = storage.read(actor, actor.org, item.key)
            if not data or len(data) > MAX_DOCUMENT:
                raise BusinessError(Code.SIZE)
            cache[item.key] = (data, sha256(data).hexdigest())
        content, digest = cache[item.key]
        for page in range(1, item.pages + 1):
            ref = Attachment(item.section, item.asset, item.revision, page, digest)
            result.append(Original(ref, item.mime, content))
    return tuple(result)


def artifact(key: str, content: bytes, mime: str) -> Artifact:
    """返回独立产物的大小和摘要。空内容、格式不符或超限拒绝。"""
    magic = {PDF: b"%PDF-", WORD: b"PK\x03\x04"}
    if not isinstance(content, bytes) or mime not in magic or not content.startswith(magic[mime]):
        raise BusinessError(Code.LAYOUT)
    if len(content) > MAX_DOCUMENT:
        raise BusinessError(Code.SIZE)
    return Artifact(key, sha256(content).hexdigest(), len(content))


def read(storage: Storage, actor: Actor, expected: Artifact | None, mime: str) -> bytes:
    """取当前账号所属组织成品，缺失或与证明不符时拒绝。"""
    if expected is None:
        raise BusinessError(Code.LAYOUT)
    check_object(actor, actor.org, expected.key)
    raw = storage.read(actor, actor.org, expected.key)
    if artifact(expected.key, raw, mime) != expected:
        raise BusinessError(Code.LAYOUT)
    return raw
