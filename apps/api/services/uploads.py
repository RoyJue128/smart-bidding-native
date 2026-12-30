# 校验上传元数据、解码边界和文件容器；不信任后缀、声明类型或原始文件名。
# 不解包到磁盘，不执行文档内容，深度解析留给隔离的文档适配器。
import base64
import binascii
import re
import zlib
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from apps.api.domain.errors import BusinessError, Code

PDF = "application/pdf"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PNG = "image/png"
JPEG = "image/jpeg"
EXTENSIONS = {PDF: ("pdf",), WORD: ("docx",), PNG: ("png",), JPEG: ("jpg", "jpeg")}
MAX_DOCUMENT = 50 * 1024 * 1024
MAX_IMAGE = 20 * 1024 * 1024
MAX_MEMBERS = 3000
MAX_UNPACKED = 4 * MAX_DOCUMENT
MAX_XML = 16 * 1024 * 1024
_DOCUMENT = "word/document.xml"
_MANIFEST = "[Content_Types].xml"


def check_size(mime: str, size: int) -> None:
    """检查标准 MIME 和实际字节数，正常无返回，失败抛 FORMAT 或 SIZE。"""
    if mime not in EXTENSIONS or size < 1:
        raise BusinessError(Code.FORMAT)
    if size > (MAX_IMAGE if mime in {PNG, JPEG} else MAX_DOCUMENT):
        raise BusinessError(Code.SIZE)


def _xml(package: ZipFile, name: str) -> ElementTree.Element:
    if package.getinfo(name).file_size > MAX_XML:
        raise BusinessError(Code.SIZE)
    content = package.read(name)
    if b"\x00" in content or b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper():
        raise BusinessError(Code.FORMAT)
    return ElementTree.fromstring(content)


def _members(package: ZipFile) -> None:
    members = package.infolist()
    if len(members) > MAX_MEMBERS or sum(item.file_size for item in members) > MAX_UNPACKED:
        raise BusinessError(Code.SIZE)
    seen: set[str] = set()
    for item in members:
        name = item.filename.casefold()
        if (
            name in seen
            or item.flag_bits & 1
            or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
            or item.orig_filename != item.filename
            or name.startswith("/")
            or "\\" in name
            or ":" in name
            or ".." in name.split("/")
            or name.endswith(".bin")
            or name.startswith(("word/embeddings/", "word/activex/"))
        ):
            raise BusinessError(Code.FORMAT)
        seen.add(name)
        if name.endswith(".rels"):
            links = _xml(package, item.filename)
            if any(link.get("TargetMode") == "External" for link in links):
                raise BusinessError(Code.FORMAT)


def _word(content: bytes) -> bool:
    if not content.startswith(b"PK\x03\x04"):
        return False
    try:
        with ZipFile(BytesIO(content)) as package:
            _members(package)
            manifest = _xml(package, _MANIFEST)
            doc = _xml(package, _DOCUMENT)
            if doc.tag != "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}document":
                return False
            return any(
                item.get("PartName") == "/" + _DOCUMENT
                and item.get("ContentType") == WORD + ".main+xml"
                for item in manifest
            )
    except (
        BadZipFile,
        KeyError,
        ElementTree.ParseError,
        ValueError,
        zlib.error,
        EOFError,
        LookupError,
    ):
        return False


def _signature(content: bytes, mime: str) -> bool:
    if mime == PDF:
        return bool(
            re.match(rb"%PDF-[12]\.\d[\r\n]", content) and content.rstrip().endswith(b"%%EOF")
        )
    if mime == PNG:
        return content.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and content.endswith(
            b"IEND\xaeB\x60\x82"
        )
    if mime == JPEG:
        return content.startswith(b"\xff\xd8\xff") and content.endswith(b"\xff\xd9")
    return _word(content)


def validate(name: str, mime: str, content: bytes, *, history: bool) -> None:
    """输入文件名、MIME、内容及所属库。通过时无返回，不匹配或超限抛 FORMAT/SIZE。"""
    check_size(mime, len(content))
    base, _, extension = name.rpartition(".")
    if (
        not base.strip()
        or len(name) > 255
        or re.search(r"[\\/\x00-\x1f:]", name)
        or extension.lower() not in EXTENSIONS[mime]
        or history
        and mime not in (PDF, WORD)
        or not _signature(content, mime)
    ):
        raise BusinessError(Code.FORMAT)


def decode(name: str, mime: str, encoded: str, *, history: bool) -> bytes:
    """输入单个上传对象的三项字段，返回验证后的原始字节。非法或超限抛 FORMAT/SIZE。"""
    size = len(encoded) // 4 * 3 - min(2, len(encoded) - len(encoded.rstrip("=")))
    check_size(mime, size)
    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise BusinessError(Code.FORMAT) from None
    validate(name, mime, content, history=history)
    return content
