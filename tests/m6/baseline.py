"""从阶段四的人工确认结果和同组织原件构造预期，独立计算各位置的 UTF-8 摘要。
不调用排版生产代码，不采信任务返回的差异统计或源文件名称。
"""

from dataclasses import dataclass
from hashlib import sha256

from apps.api.domain.layouts import Attachment, Layout, Original, Segment
from apps.api.repositories.database import Unit
from apps.api.services.access import read_object
from tests.m2.service import Group
from tests.m4.wire import Source
from tests.m5.materials import OTHER, TITLES, UPPER
from tests.m5.observations import bindings, stored
from tests.m5.upstream import FORMS
from tests.m5.wire import Book, Chapter

TABLES = FORMS | {"key"}
TITLE = "设备巡检与响应核对"
CONTRACT = "业绩合同与履约核对"
LINE_ONE = "  巡检设备核对首段，保留空格。"
LINE_TWO = "原件核对次段  不合并空格！  "
TEXT = LINE_ONE + "\n\n" + LINE_TWO
STAMP = "草稿-仅供内部核对"


@dataclass(frozen=True, repr=False)
class Baseline:
    book: Book
    key: str
    segments: tuple[Segment, ...]
    originals: tuple[Original, ...]


def split(chapter: Chapter) -> tuple[Segment, ...]:
    """以页面读回的整章为输入。仅归一化换行，返回保留空段和空单元格的有序清单。"""
    parts = [Segment(chapter.id, "heading", 0, 0, chapter.title)]
    normalized = chapter.human.replace("\r\n", "\n").replace("\r", "\n")
    for row, line in enumerate(normalized.split("\n"), 1):
        if chapter.mode not in TABLES:
            parts.append(Segment(chapter.id, "paragraph", row, 0, line))
            continue
        for column, cell in enumerate(line.split("｜"), 1):
            parts.append(Segment(chapter.id, "cell", row, column, cell))
    return tuple(parts)


def _original(group: Group, section: str, ref: Source) -> Original:
    assert ref.kind == "asset"
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        entry = tx.entry("asset", ref.id)
        assert entry.revision == ref.revision and 1 <= ref.page <= entry.pages
        assert entry.category in {"qualification", "contract"} and entry.status == "ready"
        actor = tx.actor
    content = read_object(
        group.db, actor, group.app.state.storage, entry.file_id, entry.file_revision
    )
    original = Attachment(section, ref.id, ref.revision, ref.page, sha256(content).hexdigest())
    return Original(original, entry.mime, content)


def freeze(group: Group, book: Book, key: str) -> Baseline:
    """确认所有来源、标题、人工版本与四张确定性表，冻结真实授权的绑定页。"""
    assert book.states[:4] == ["confirmed"] * 4 and book.package == "1"
    assert book.status == "confirmed" and book.one(key).human == TEXT
    assert book.totalWan == "462.00" and book.rmbUpper == UPPER
    assert tuple(c.title for c in book.sections if not c.parent) == TITLES
    assert {c.mode for c in book.sections} >= FORMS | {"template", "text"}
    saved = stored(group, book)
    bindings(group, book)
    for chapter, node, value in zip(book.sections, saved.nodes, saved.sections, strict=True):
        assert chapter.id == node.id == value.id and chapter.title == node.title
        assert value.confirmed and chapter.confirmed and chapter.version == value.version > 0
        assert chapter.human == value.human and OTHER not in chapter.human
        if chapter.mode in FORMS:
            assert book.totalWan in chapter.human and UPPER in chapter.human
    ordered = sorted(book.sections, key=lambda c: c.mode != "template")
    segments = tuple(part for chapter in ordered for part in split(chapter))
    files = tuple(_original(group, c.id, ref) for c in ordered for ref in c.assets)
    assert [file.ref.page for file in files] == [1, 1, 2, 3]
    assert len({file.ref.digest for file in files}) == 2
    return Baseline(book, key, segments, files)


def verified(before: Baseline, state: Layout) -> None:
    """比对每个稳定位置的双侧哈希、增删字符数和附件顺序，任何缺失均失败。"""
    proof = state.proof
    assert proof and not proof.failures
    assert state.project == before.book.id and state.package == before.book.package
    assert state.status in {"ready", "confirmed"} and state.docx and state.pdf
    for part, pair in zip(before.segments, proof.comparisons, strict=True):
        assert (pair.section, pair.kind, pair.row, pair.column) == (
            part.section,
            part.kind,
            part.row,
            part.column,
        )
        assert pair.before == pair.after == sha256(part.text.encode()).hexdigest()
        assert pair.added == pair.deleted == 0
    assert [p.number for p in state.pages] == list(range(1, len(state.pages) + 1))
    assert [p.attachment for p in state.pages if p.area == "attachment"] == [
        file.ref for file in before.originals
    ]
