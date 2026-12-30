# 用合成内容覆盖入口类型、大小、容器和文件名约束。
# 不读取生产资料，不调用解析器或外部依赖。
import base64
from io import BytesIO
from zipfile import ZipFile

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.services.uploads import check_size, decode, validate

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.mark.parametrize(
    ("mime", "limit"),
    [
        ("application/pdf", 52428800),
        (WORD, 52428800),
        ("image/jpeg", 20971520),
        ("image/png", 20971520),
    ],
)
def test_byte_limits(mime: str, limit: int) -> None:
    check_size(mime, limit)
    with pytest.raises(BusinessError, match="FILE_TOO_LARGE"):
        check_size(mime, limit + 1)
    with pytest.raises(BusinessError):
        check_size(mime, 0)


@pytest.mark.parametrize(
    "name", ["../a.pdf", "a\\b.pdf", "a.jpg", "a.doc", "a.pdf.exe", "a.pdf\x00"]
)
def test_bad_name(name: str) -> None:
    with pytest.raises(BusinessError, match="UNSUPPORTED_FILE"):
        validate(name, "application/pdf", PDF, history=False)


def test_encoding_and_header() -> None:
    encoded = base64.b64encode(PDF).decode()
    assert decode("a.PDF", "application/pdf", encoded, history=True) == PDF
    for invalid in (encoded + "!", "data:application/pdf;base64," + encoded, "非编码"):
        with pytest.raises(BusinessError):
            decode("a.pdf", "application/pdf", invalid, history=False)
    for payload in (b"not-pdf", b"%PDF-1.7", b""):
        with pytest.raises(BusinessError):
            validate("a.pdf", "application/pdf", payload, history=False)


def _word(extra: str) -> bytes:
    out = BytesIO()
    with ZipFile(out, "w") as document:
        document.writestr(
            "[Content_Types].xml",
            '<Types><Override PartName="/word/document.xml" ContentType="'
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
            '"/></Types>',
        )
        document.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body/></w:document>",
        )
        if extra:
            document.writestr(extra, "other")
    return out.getvalue()


def test_docx_members() -> None:
    validate("a.docx", WORD, _word(""), history=True)
    for extra in ("../a", "word/vbaProject.bin", "word/embeddings/object.bin"):
        with pytest.raises(BusinessError):
            validate("a.docx", WORD, _word(extra), history=True)


def test_image_only_in_assets() -> None:
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    validate("a.png", "image/png", image, history=False)
    with pytest.raises(BusinessError):
        validate("a.png", "image/png", image, history=True)
    with pytest.raises(BusinessError):
        validate("a.jpg", "image/jpeg", image, history=False)
