# 资料输入和水印预览的边界，文件由无网络、无宿主挂载的单次进程处理。
# 不接收文件路径、业务身份或密钥，不绕过服务层授权和上传校验。
import json
import re
from typing import Annotated

from pydantic import Field, TypeAdapter, ValidationError

from apps.api.clients.documents.fields import CATEGORIES, candidates
from apps.api.clients.documents.ocr import RAPID, Score, process
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Parsed

WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TYPES = {
    "application/pdf": ("pdf", b"%PDF-", 52428800),
    WORD: ("docx", b"PK\x03\x04", 52428800),
    "image/png": ("png", b"\x89PNG\r\n\x1a\n", 20971520),
    "image/jpeg": ("jpeg", b"\xff\xd8\xff", 20971520),
}
MAX_PAGES = 2000
MAX_TEXT = 2_000_000
MAX_OUTPUT = 32 * 1024 * 1024
type Line = tuple[Annotated[str, Field(min_length=1, max_length=MAX_TEXT)], Score]
_PAGES = TypeAdapter(tuple[tuple[Line, ...], ...])


def _message(content: bytes, mime: str, number: int, alias: str) -> bytes:
    if mime not in TYPES:
        raise BusinessError(Code.BAD)
    fmt, magic, limit = TYPES[mime]
    if not content.startswith(magic) or len(content) > limit:
        raise BusinessError(Code.BAD)
    return json.dumps([fmt, number, alias]).encode() + b"\n" + content


class LocalDocuments:
    def __init__(self, *, image: str | None = None) -> None:
        self._image = image or RAPID

    def parse(self, content: bytes, mime: str, category: str) -> Parsed:
        """输入内存原件、MIME 和类别，返回分页文本及候选。无效输入或处理失败拒绝。"""
        if category not in CATEGORIES or (category == "history" and mime.startswith("image/")):
            raise BusinessError(Code.BAD)
        raw = process(_message(content, mime, 0, ""), "parse", self._image)
        if len(raw) > MAX_OUTPUT:
            raise BusinessError(Code.BAD)
        try:
            rows = _PAGES.validate_json(raw)
        except ValidationError:
            raise BusinessError(Code.OFFLINE) from None
        pages = tuple("\n".join(line for line, _ in page) for page in rows)
        if not 1 <= len(rows) <= MAX_PAGES or sum(map(len, pages)) > MAX_TEXT:
            raise BusinessError(Code.BAD)
        return Parsed(pages, candidates(category, rows))

    def preview(self, content: bytes, mime: str, page: int, alias: str) -> bytes:
        """按已授权原件、页码和别名返回带水印 PNG。非法页码或缺少别名时拒绝。"""
        if type(page) is not int or not 1 <= page <= MAX_PAGES:
            raise BusinessError(Code.BAD)
        if not re.fullmatch(r"[\w\- .]{1,32}", alias) or not alias.strip():
            raise BusinessError(Code.DENIED)
        png = process(_message(content, mime, page, alias), "preview", self._image)
        if not png.startswith(TYPES["image/png"][1]) or len(png) > MAX_OUTPUT:
            raise BusinessError(Code.OFFLINE)
        return png
