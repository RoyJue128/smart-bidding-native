"""用预标原文及独立像素参照核对水印预览，不信任前端回显的页码与框。
原件与补遗在各自文件内可以使用相同 ref，定位还须绑定文件及项目版本。
"""

from base64 import b64decode
from collections.abc import Callable
from decimal import Decimal

import httpx
import pymupdf
from pydantic import PositiveInt

from apps.api.domain.tenders import Line, Splitter, Tenders
from tests.m1.scenarios import PROJECTS
from tests.m2.materials import DOCX, Upload
from tests.m2.service import Group
from tests.m2.wire import Public, Receipt, check_footer, denied, read, request
from tests.m3.materials import AMENDED_DAY, OPEN, ORIGINAL_DAY, addendum, packages, raster, word
from tests.m3.review import REVIEW, batch, blocked
from tests.m3.wire import SCAN, Box, Clause, State, finish, route, select, upload
from tests.test_tender_documents import _structured_word

PNG: Callable[[bytes], pymupdf.Pixmap] = pymupdf.Pixmap
SCALE: Callable[[float, float], pymupdf.Matrix] = pymupdf.Matrix


class Page(Public):
    anchorId: str
    revision: PositiveInt
    page: PositiveInt
    bbox: Box
    imageBase64: str


def _preview(client: httpx.Client, state: State, row: Clause, alias: str) -> bytes:
    params: dict[str, int | str] = {"revision": state.revision, "anchorId": row.anchorId}
    reply = client.get(route(state, "previews"), params=params)
    frame = read(reply, Page)
    assert {"private", "no-store"} <= set(reply.headers["cache-control"].split(", "))
    assert (frame.anchorId, frame.revision) == (row.anchorId, state.revision)
    assert (frame.page, frame.bbox) == (row.page, row.bbox)
    assert frame.bbox.x0 < frame.bbox.x1 and frame.bbox.y0 < frame.bbox.y1
    image = b64decode(frame.imageBase64, validate=True)
    assert image.startswith(b"\x89PNG\r\n\x1a\n")
    check_footer(image, alias, frame.page)
    return image


def _black(image: pymupdf.Pixmap, rect: pymupdf.Rect, scale: float) -> set[int]:
    # 只比较预标词的字形，避免同一行的大段相同文字掩盖数值差异。
    left, right = int(rect.x0 * scale), int(rect.x1 * scale)
    top, bottom = int(rect.y0 * scale), int(rect.y1 * scale)
    pixels = bytes(image.samples)
    return {
        y * image.width + x
        for y in range(top, bottom)
        for x in range(left, right)
        if pixels[y * image.stride + x * image.n] < 95
    }


def _glyphs(file: Upload, image: bytes, page: int, token: str, row: Clause) -> None:
    actual = PNG(image)
    with OPEN(stream=file.body, filetype="pdf") as pdf:
        source = pdf[page - 1]
        matches = source.search_for(token)
        assert len(matches) == 1
        bounds = source.rect
        baseline = matches[0]
        # 短边光栅尺寸向上取整，按长边的统一倍率复现位置，避免重复拉伸。
        scale = actual.width / bounds.width
        expected = source.get_pixmap(matrix=SCALE(scale, scale), alpha=False)
        assert (actual.width, actual.height) == (expected.width, expected.height)
    assert row.page == page and row.bbox and not row.uncertain
    cx = (baseline.x0 + baseline.x1) / 2 / bounds.width
    cy = (baseline.y0 + baseline.y1) / 2 / bounds.height
    assert row.bbox.x0 <= cx <= row.bbox.x1 and row.bbox.y0 <= cy <= row.bbox.y1
    assert row.bbox.y1 - row.bbox.y0 < 0.10
    observed, reference = _black(actual, baseline, scale), _black(expected, baseline, scale)
    assert reference and len(observed & reference) * 100 >= 95 * len(observed | reference)


def original(group: Group, state: State) -> None:
    """复核两成员各自的可见水印，原文页与行内字形须匹配独立文件。"""
    source = packages()
    for token in ("165", "备用电池"):
        row = state.one(token)
        first = _preview(group.first, state, row, "内部管理员")
        peer = _preview(group.peer, state, row, "投标专员")
        assert first != peer
        _glyphs(source, first, 4, token, row)
    _preview(group.first, state, state.one("投标函"), "内部管理员")


def collision(group: Group, state: State) -> None:
    """核对不同文档同序号条款、旧锚点和补遗新锚点，错版不得返回页面。"""
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Tenders)
        snapshot = tx.tender(state.id)
        assert snapshot and len(snapshot.changes) == 1
        before, after = snapshot.changes[0].before, snapshot.changes[0].after
        assert before and after and before.document != after.document
        assert before.line.ref == after.line.ref == "2"
        assert before.id == f"d{before.document}-2" and after.id == f"d{after.document}-2"
        assert before.line.number == after.line.target == "2.3"
    difference = state.changes[0]
    assert difference.before and difference.after
    old = _preview(group.first, state, difference.before, "内部管理员")
    new = _preview(group.first, state, difference.after, "内部管理员")
    _glyphs(packages(), old, 1, ORIGINAL_DAY, difference.before)
    _glyphs(addendum(), new, 1, AMENDED_DAY, difference.after)
    assert old != new
    params: dict[str, int | str] = {
        "revision": state.revision - 1,
        "anchorId": difference.before.anchorId,
    }
    denied(group.first.get(route(state, "previews"), params=params), 409, "STALE_VERSION")


def _line(splitter: Splitter, sample: Upload, term: str) -> Line:
    document = splitter.split(sample.body, sample.mime)
    lines = [line for line in document.lines if term in line.text.replace(" ", "")]
    assert len(lines) == 1
    return lines[0]


def parse_sources(splitter: Splitter) -> None:
    """用实际转换与图像识别检查 Word 节点、PDF 表格、扫描页和 OCR 单位。"""
    docx = _line(splitter, word(), "120日")
    assert docx.node and docx.page == 2 and docx.bbox and not docx.uncertain
    assert docx.confidence == "1"
    picture = _line(splitter, raster(), "交货期")
    assert picture.page == 1 and picture.bbox and picture.confidence
    assert Decimal(0) <= Decimal(picture.confidence) <= Decimal(1)
    target = _line(splitter, packages(), "备用电池")
    assert target.page == 4 and target.package == "2" and target.is_table


def docx_preview(group: Group, state: State) -> None:
    """读取补传 Word 的转换页，定位与真实 DOCX 节点需一致。"""
    row = state.one("120日")
    assert row.page == 2 and not row.uncertain and row.bbox
    _preview(group.peer, state, row, "投标专员")


def repeated_nodes(group: Group) -> None:
    """同文两段必须保留两个不同结构节点，不得猜页、预览、批量或逐条误确认。"""
    sample = Upload("duplicate.docx", DOCX, _structured_word())
    ticket = read(group.first.post(PROJECTS, json=upload(sample)), Receipt, 202)
    ready = select(group.first, finish(group.first, ticket, SCAN), "all")
    rows = [r for r in ready.rows if "同名段落" in r.original]
    assert len(rows) == 2 and len({r.anchorId for r in rows}) == 2
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Tenders)
        snapshot = tx.tender(ready.id)
        assert snapshot
        nodes = {c.line.node for c in snapshot.clauses if "同名段落" in c.line.text}
        assert len(nodes) == 2 and all(node.startswith("/w:document/") for node in nodes)
    for row in rows:
        assert row.uncertain and not row.confirmed and row.page is None and row.bbox is None
        params: dict[str, int | str] = {"revision": ready.revision, "anchorId": row.anchorId}
        denied(group.first.get(route(ready, "previews"), params=params), 409, "TENDER_CONFLICT")
        payload = request(ready.revision, mode="single", items=[row.id])
        denied(group.first.post(route(ready, REVIEW), json=payload), 409, "TENDER_CONFLICT")
    after = batch(group.first, ready)
    assert [r for r in after.rows if "同名段落" in r.original] == rows
    blocked(group.first, after)
