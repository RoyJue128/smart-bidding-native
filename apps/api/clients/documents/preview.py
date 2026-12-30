# 为隔离验收夹具分页，按源行定位，仅在内存中生成已叠会话别名的 PNG。
# 固定排版只适用于这一个脱敏样本。不开启真实文件导入或任意路径读取。
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Self

import pymupdf

from apps.api.domain.anchors import ALIAS, Anchor, BoundingBox, Failure, PreviewError, Project

_SAMPLE = Path(__file__).resolve().parents[4] / "sample_data" / "tender_sample_01.md"
_SAMPLE_SHA256 = "83103d9abdb7b371b621db7f187cef009b238e1c07a2d1387d8e88d6935327f5"
_SOURCE_LINES = {"anchor-01": 3, "anchor-02": 11}
_PAGE_COUNT = 3
_PAGE_WIDTH, _PAGE_HEIGHT = 1000, 1400
_TOP, _ROW_HEIGHT = 140, 70
_LEFT, _BASELINE, _LINE_STEP = 92, 25, 21
_TEXT_SIZE, _LINE_CHARS, _MAX_LINES = 16, 50, 3
_MARK_ORIGIN = (750, 1302)
_MARK_SIZE = 28
_MARK_COLOR = (0.55, 0.55, 0.55)
_MARK_ZONE_TOP = 1240
_BOX_LEFT, _BOX_RIGHT, _BOX_HEIGHT = 0.08, 0.92, 84
_DRAW_LOCK = Lock()
_NEW_DOCUMENT: Callable[[], pymupdf.Document] = pymupdf.open
type Rows = tuple[tuple[int, str], ...]


def _paginate() -> tuple[Rows, ...]:
    if _SAMPLE.is_symlink() or _SAMPLE.parent.is_symlink():
        raise PreviewError(Failure.SERVICE_UNAVAILABLE)
    raw = _SAMPLE.read_bytes()
    if sha256(raw).hexdigest() != _SAMPLE_SHA256:
        raise PreviewError(Failure.SERVICE_UNAVAILABLE)
    pages: list[list[tuple[int, str]]] = [[]]
    for line_no, text in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if text == "---":
            pages.append([])
        elif text.strip() or pages[-1]:
            pages[-1].append((line_no, text))
    if len(pages) != _PAGE_COUNT or not all(pages):
        raise PreviewError(Failure.SERVICE_UNAVAILABLE)
    return tuple(tuple(rows) for rows in pages)


def _locate(pages: tuple[Rows, ...], source_line: int) -> tuple[int, BoundingBox]:
    for page_no, rows in enumerate(pages, start=1):
        for row, (line_no, _) in enumerate(rows):
            if line_no != source_line:
                continue
            top = _TOP + row * _ROW_HEIGHT
            return page_no, BoundingBox(
                _BOX_LEFT, top / _PAGE_HEIGHT, _BOX_RIGHT, (top + _BOX_HEIGHT) / _PAGE_HEIGHT
            )
    raise PreviewError(Failure.SERVICE_UNAVAILABLE)


def _draw_text(page: pymupdf.Page, rows: Rows) -> None:
    for row, (_, text) in enumerate(rows):
        top = _TOP + row * _ROW_HEIGHT
        if top + _ROW_HEIGHT > _MARK_ZONE_TOP or len(text) > _LINE_CHARS * _MAX_LINES:
            raise PreviewError(Failure.SERVICE_UNAVAILABLE)
        for offset in range(0, len(text), _LINE_CHARS):
            baseline = top + _BASELINE + (offset // _LINE_CHARS) * _LINE_STEP
            page.insert_text(
                (_LEFT, baseline),
                text[offset : offset + _LINE_CHARS],
                fontsize=_TEXT_SIZE,
                fontname="china-s",
            )


def _render(rows: Rows, alias: str) -> bytes:
    # 避免并发进入同一进程内的 MuPDF 上下文，且每次渲染都创建全新页面。
    with _DRAW_LOCK, _NEW_DOCUMENT() as document:
        page = document.new_page(width=_PAGE_WIDTH, height=_PAGE_HEIGHT)
        _draw_text(page, rows)
        written = page.insert_text(
            _MARK_ORIGIN,
            alias,
            fontname="helv",
            fontsize=_MARK_SIZE,
            color=_MARK_COLOR,
            fill_opacity=1,
        )
        if written != 1:
            raise PreviewError(Failure.SERVICE_UNAVAILABLE)
        picture = page.get_pixmap(colorspace=pymupdf.csRGB, alpha=False)
        return bytes(picture.tobytes("png"))


@dataclass(frozen=True, slots=True)
class LocalPreview:
    _project: Project
    _pages: tuple[Rows, ...]

    @classmethod
    def from_sample(
        cls, *, org_id: str, project_id: str, revision: int, stage: int, confirmed_through: int
    ) -> Self:
        """用测试端指定的项目归属和阶段生成隔离夹具，样本不符抛 PreviewError。"""
        try:
            pages = _paginate()
        except (OSError, UnicodeError):
            raise PreviewError(Failure.SERVICE_UNAVAILABLE) from None
        project = Project(org_id, project_id, revision, stage, confirmed_through)
        return cls(project, pages)

    def ready(self) -> bool:
        """无入参，返回当前只读夹具是否完整，无业务异常。"""
        return len(self._pages) == _PAGE_COUNT and all(self._pages)

    def lookup(self, org_id: str, project_id: str, anchor_id: str) -> Anchor | None:
        """按组织和项目查询锚点，不可见返回空，源行不符抛 PreviewError。"""
        if (org_id, project_id) != (self._project.org_id, self._project.project_id):
            return None
        source_line = _SOURCE_LINES.get(anchor_id)
        if source_line is None:
            return None
        page, box = _locate(self._pages, source_line)
        return Anchor(self._project, anchor_id, self._project.revision, page, box)

    def render(self, anchor: Anchor, alias: str) -> bytes:
        """按授权锚点和当前会话别名绘制 PNG，定位或水印绘制失败抛 PreviewError。"""
        project = anchor.project
        if self.lookup(project.org_id, project.project_id, anchor.anchor_id) != anchor:
            raise PreviewError(Failure.FORBIDDEN)
        if not ALIAS.fullmatch(alias):
            raise PreviewError(Failure.FORBIDDEN)
        try:
            return _render(self._pages[anchor.page - 1], alias)
        except (ValueError, RuntimeError, OSError):
            raise PreviewError(Failure.SERVICE_UNAVAILABLE) from None
