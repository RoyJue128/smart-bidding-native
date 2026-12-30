"""核验脱敏样本分页和预标位置，给真实预览提供独立的对照。
夹具自检无法证明插件、账号水印或服务端定位通过。
"""

import base64
import hashlib
import sys
from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient


def test_sample_pagination(sample_pages: tuple[tuple[int, ...], ...]) -> None:
    assert sample_pages == (tuple(range(1, 9)), tuple(range(10, 18)), tuple(range(19, 27)))


@pytest.mark.parametrize(
    ("anchor", "page", "line", "expected"),
    [
        ("anchor-01", 1, 3, (0.08, 0.20, 0.92, 0.26)),
        ("anchor-02", 2, 11, (0.08, 0.10, 0.92, 0.16)),
    ],
)
def test_local_reference(
    reference_pages: tuple[dict[int, tuple[float, ...]], ...],
    anchor: str,
    page: int,
    line: int,
    expected: tuple[float, ...],
) -> None:
    left, top, right, bottom = expected
    x0, y0, x1, y1 = reference_pages[page - 1][line]
    assert left <= x0 < x1 <= right, anchor
    assert top <= y0 < y1 <= bottom, anchor


PREVIEW_PATH = "/api/projects/project-01/previews"
VALID_QUERY = "anchorId=anchor-01&revision=1"


def test_healthy_public_endpoint(anonymous: TestClient) -> None:
    response = anonymous.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_anonymous_preview_denied(anonymous: TestClient) -> None:
    response = anonymous.get(f"{PREVIEW_PATH}?{VALID_QUERY}")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize(
    ("path", "query", "status", "code"),
    [
        (PREVIEW_PATH.replace("project-01", "project-02"), VALID_QUERY, 403, "FORBIDDEN"),
        (PREVIEW_PATH, "anchorId=anchor-01&revision=2", 409, "STALE_VERSION"),
        (PREVIEW_PATH, "anchorId=anchor-01&revision=0", 422, "INVALID_REQUEST"),
        (PREVIEW_PATH, "anchorId=anchor-01&revision=2147483648", 422, "INVALID_REQUEST"),
        (PREVIEW_PATH, "revision=1", 422, "INVALID_REQUEST"),
        (PREVIEW_PATH, "anchorId=anchor-01", 422, "INVALID_REQUEST"),
        (PREVIEW_PATH, VALID_QUERY + "&anchorId=anchor-02", 422, "INVALID_REQUEST"),
        (PREVIEW_PATH, VALID_QUERY + "&revision=1", 422, "INVALID_REQUEST"),
        *(
            (PREVIEW_PATH, VALID_QUERY + f"&{field}=1", 422, "INVALID_REQUEST")
            for field in ("orgId", "account", "page", "path", "stage")
        ),
    ],
)
def test_preview_rejects_invalid_request(
    member: TestClient, path: str, query: str, status: int, code: str
) -> None:
    response = member.get(f"{path}?{query}")
    assert response.status_code == status
    error = response.json()
    assert set(error) == {"code", "message", "detail"}
    assert error["code"] == code
    assert "请" in error["message"]
    assert error["detail"] in ({}, {"field": "anchorId"}, {"field": "revision"}, {"field": "id"})


@pytest.mark.parametrize(
    ("anchor", "page", "top", "bottom"),
    [("anchor-01", 1, 0.20, 0.26), ("anchor-02", 2, 0.10, 0.16)],
)
def test_member_page(member: TestClient, anchor: str, page: int, top: float, bottom: float) -> None:
    response = member.get(PREVIEW_PATH, params={"anchorId": anchor, "revision": 1})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    payload = response.json()
    assert set(payload) == {"anchorId", "page", "revision", "bbox", "imageBase64"}
    assert (payload["anchorId"], payload["page"], payload["revision"]) == (anchor, page, 1)
    assert payload["bbox"] == {"x0": 0.08, "y0": top, "x1": 0.92, "y1": bottom}
    _verify_png(base64.b64decode(payload["imageBase64"], validate=True), "M0-A", page)


MAKE_DOCUMENT: Callable[[], pymupdf.Document] = pymupdf.open
DECODE: Callable[[bytes], pymupdf.Pixmap] = pymupdf.Pixmap
WATERMARK = (720, 1240, 980, 1340)


def _region(pixels: bytes, box: tuple[int, int, int, int]) -> bytes:
    left, top, right, bottom = box
    return b"".join(
        pixels[3 * (1000 * row + left) : 3 * (1000 * row + right)] for row in range(top, bottom)
    )


def _expected_mark(alias: str) -> bytes:
    with MAKE_DOCUMENT() as document:
        page = document.new_page(width=1000, height=1400)
        if alias:
            page.insert_text(
                (750, 1302), alias, fontsize=28, fontname="helv", color=(0.55, 0.55, 0.55)
            )
        return _region(page.get_pixmap().samples, WATERMARK)


def _check_mark(mark: bytes, alias: str) -> None:
    # 比较独立绘制的全部像素，失败时也不在断言输出中展开图片。
    actual = hashlib.sha256(mark).digest()
    expected = hashlib.sha256(_expected_mark(alias)).digest()
    assert actual == expected, "账号水印不符或缺失"


def _verify_png(data: bytes, alias: str, number: int) -> None:
    assert data[:8] == bytes.fromhex("89504e470d0a1a0a")
    image = DECODE(data)
    assert (image.width, image.height, image.n) == (1000, 1400, 3)
    _check_mark(_region(image.samples, WATERMARK), alias)
    top, bottom = {1: (280, 364), 2: (140, 224)}[number]
    source = Path(__file__).resolve().parents[1] / "sample_data/tender_sample_01.md"
    lines = source.read_text(encoding="utf-8").splitlines()
    index = {1: 2, 2: 10}[number]
    line = lines[index]
    with MAKE_DOCUMENT() as reference:
        page = reference.new_page(width=1000, height=1400)
        page.insert_text((92, top + 25), line, fontsize=16, fontname="china-s")
        # 高亮带高 84 像素、行距 70 像素，底边也可能覆盖下一行的字顶。
        following = lines[index + 1][:50]
        if following:
            page.insert_text((92, top + 95), following, fontsize=16, fontname="china-s")
        zone = (80, top, 920, bottom)
        expected = _region(page.get_pixmap().samples, zone)
        observed = _region(image.samples, zone)
        assert min(expected) < 255, "预标原文行为空"
        assert hashlib.sha256(observed).digest() == hashlib.sha256(expected).digest(), (
            "服务端预览与预标源行不符"
        )


@pytest.mark.parametrize("alias", ["M0-B", ""])
def test_missing_or_wrong_watermark(alias: str) -> None:
    with pytest.raises(AssertionError, match="水印"):
        _check_mark(_expected_mark(alias), "M0-A")


@pytest.mark.parametrize(("anchor", "page"), [("anchor-01", 1), ("anchor-02", 2)])
def test_member_switch(second_member: TestClient, anchor: str, page: int) -> None:
    response = second_member.get(PREVIEW_PATH, params={"anchorId": anchor, "revision": 1})
    assert response.status_code == 200
    image = base64.b64decode(response.json()["imageBase64"], validate=True)
    _verify_png(image, "M0-B", page)
    with pytest.raises(AssertionError, match="水印"):
        _verify_png(image, "M0-A", page)


def test_unavailable_source_fails_closed(
    member: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from apps.api.clients.documents.preview import LocalPreview
    from apps.api.domain.anchors import Failure, PreviewError

    def unavailable(*args: object) -> None:
        raise PreviewError(Failure.SERVICE_UNAVAILABLE)

    monkeypatch.setattr(LocalPreview, "ready", unavailable)
    monkeypatch.setattr(LocalPreview, "lookup", unavailable)
    for url in ("/health", f"{PREVIEW_PATH}?{VALID_QUERY}"):
        response = member.get(url)
        assert response.status_code == 503
        assert response.json() == {
            "code": "SERVICE_UNAVAILABLE",
            "message": "服务暂不可用，请稍后重试。",
            "detail": {},
        }


def test_wrong_origin_is_rejected(member: TestClient) -> None:
    response = member.get(
        f"{PREVIEW_PATH}?{VALID_QUERY}", headers={"Origin": "http://127.0.0.1:8102"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


if __name__ == "__main__":
    _verify_png(sys.stdin.buffer.read(), "M0-A", int(sys.argv[1]))
