# 仅在无网容器内处理已校验的 PDF、Office 转换件和图片。按页提取文本和扫描内容。
# 预览在新画布叠加别名水印，不传递原始文件、注解、脚本或附件。
import json
from collections.abc import Callable

import pymupdf

_OPEN: Callable[..., pymupdf.Document] = pymupdf.open
_PIXMAP: Callable[[bytes], pymupdf.Pixmap] = pymupdf.Pixmap
_MATRIX: Callable[[float, float], pymupdf.Matrix] = pymupdf.Matrix

MAX_PAGES = 2000
MAX_TEXT = 2_000_000
LONG_EDGE = 1800
FONT = "china-s"
type Lines = list[tuple[str, str]]


def _raster(page: pymupdf.Page) -> bytes:
    size = page.rect
    scale = LONG_EDGE / max(size.width, size.height)
    pixels = page.get_pixmap(
        matrix=_MATRIX(scale, scale), colorspace=pymupdf.csRGB, alpha=False, annots=False
    )
    encode: Callable[[str], bytes] = pixels.tobytes
    return encode("png")


def _marked(page: pymupdf.Page, alias: str, number: int) -> bytes:
    pixels = _raster(page)
    with _OPEN() as frame:
        image = _PIXMAP(pixels)
        width = max(960, image.width)
        height = max(240, image.height)
        sheet = frame.new_page(width=width, height=height)
        sheet.insert_image(sheet.rect, stream=pixels)
        stamp = f"{alias}  ·  第 {number} 页"
        for ratio in (0.16, 0.5, 0.84):
            baseline = int(height * ratio)
            sheet.insert_text(
                (36, baseline),
                stamp,
                fontname=FONT,
                fontsize=21,
                color=(0.3, 0.4, 0.65),
                fill_opacity=0.55,
            )
        # 页脚固定留白，深色原图也能看到别名。
        sheet.draw_rect(
            (0, height - 42, width, height), color=None, fill=(1, 1, 1), fill_opacity=0.88
        )
        sheet.insert_text((24, height - 14), stamp, fontname=FONT, fontsize=19)
        return bytes(sheet.get_pixmap(alpha=False).tobytes("png"))


def _page(page: pymupdf.Page, scan: Callable[[bytes], Lines]) -> Lines:
    get_text: Callable[..., str] = page.get_text
    text = get_text("text", sort=True).strip()
    if text:
        return [(line, "1") for line in text.splitlines() if line.strip()]
    return scan(_raster(page))


def extract(
    content: bytes, fmt: str, number: int, alias: str, scan: Callable[[bytes], Lines]
) -> bytes:
    """按限定格式、页码和别名渲染单页或返回全本行记录。无效页、加密或超限时拒绝。"""
    with _OPEN(stream=content, filetype=fmt) as doc:
        if doc.needs_pass or not 1 <= doc.page_count <= MAX_PAGES:
            raise ValueError
        if number:
            if not alias or not 1 <= number <= doc.page_count:
                raise ValueError
            return _marked(doc[number - 1], alias, number)
        if fmt in {"png", "jpeg"}:
            return json.dumps([scan(content)], ensure_ascii=False).encode()
        pages = []
        size = 0
        for page in doc:
            lines = _page(page, scan)
            size += sum(len(line) + 1 for line, _ in lines)
            if size > MAX_TEXT:
                raise ValueError
            pages.append(lines)
        return json.dumps(pages, ensure_ascii=False).encode()
