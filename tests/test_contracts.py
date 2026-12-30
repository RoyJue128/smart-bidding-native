"""按已冻结的 OpenAPI 原件核对请求、响应、负例和生成类型。
合成 PNG 只验证格式与标注，真实账号水印由独占预览实验核验。
"""

import base64
import hashlib
import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps/web"
CONTRACT = ROOT / "apps/contracts/openapi.json"
EXPECTED_DIGEST = "22386c327fbdf7c8bf3169e0a888c889a94a58c702dcd35cf38d073733aaf2cf"
PREVIEW = "/api/projects/{id}/previews"
SCHEMAS = "#/components/schemas/"
ERRORS = {
    "401": "UNAUTHENTICATED",
    "403": "FORBIDDEN",
    "409": "STALE_VERSION",
    "422": "INVALID_REQUEST",
    "503": "SERVICE_UNAVAILABLE",
}
PUBLIC_FIELDS = {"id", "revision", "anchorId"}
FIELD_SETS = {
    "Health": {"status"},
    "WatermarkedPage": {"anchorId", "revision", "page", "bbox", "imageBase64"},
    "BoundingBox": {"x0", "y0", "x1", "y1"},
    "ErrorResponse": {"code", "message", "detail"},
}


def _obj(value: object, *keys: str) -> dict[str, object]:
    for key in keys:
        assert isinstance(value, dict)
        value = value[key]
    assert isinstance(value, dict)
    return value


@pytest.fixture(scope="module")
def contract() -> dict[str, object]:
    raw = CONTRACT.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_DIGEST, "契约变更须重新对齐"
    return _obj(json.loads(raw))


def test_operations(contract: dict[str, object]) -> None:
    assert _obj(contract, "info")["version"] == "0.1.0"
    paths = _obj(contract, "paths")
    assert set(paths) == {"/health", PREVIEW}
    for endpoint in paths:
        assert set(_obj(paths, endpoint)) == {"get"}
    health = _obj(paths, "/health", "get")
    assert health["security"] == []
    assert set(_obj(health, "responses")) == {"200", "503"}
    body = _obj(health, "responses", "200", "content", "application/json")
    assert body["example"] == {"status": "ok"}
    assert body["schema"] == {"$ref": SCHEMAS + "Health"}
    preview = _obj(paths, PREVIEW, "get")
    assert preview["security"] == [{"MemberSession": []}]
    session = _obj(contract, "components", "securitySchemes", "MemberSession")
    assert (session["type"], session["in"], session["name"]) == ("apiKey", "cookie", "session")
    assert "requestBody" not in preview
    assert set(_obj(preview, "responses")) == {"200", *ERRORS}
    header = _obj(preview, "responses", "200", "headers", "Cache-Control", "schema")
    assert header["const"] == "private, no-store"


def test_request_parameters(contract: dict[str, object]) -> None:
    parameters = _obj(contract, "paths", PREVIEW, "get")["parameters"]
    assert isinstance(parameters, list) and len(parameters) == 3
    expected = {
        "id": ("path", "string", "project-01"),
        "anchorId": ("query", "string", "anchor-01"),
        "revision": ("query", "integer", 1),
    }
    assert {item["name"] for item in parameters} == PUBLIC_FIELDS
    for item in parameters:
        assert item["required"] is True
        shape = item["schema"]
        assert (item["in"], shape["type"], item["example"]) == expected[item["name"]]
        if item["name"] == "revision":
            assert (shape["minimum"], shape["maximum"]) == (1, 2_147_483_647)
        else:
            assert (shape["minLength"], shape["maxLength"]) == (1, 64)


def test_closed_schemas(contract: dict[str, object]) -> None:
    schemas = _obj(contract, "components", "schemas")
    for name, keys in FIELD_SETS.items():
        schema = _obj(schemas, name)
        assert schema["additionalProperties"] is False
        assert set(_obj(schema, "properties")) == keys
        required = schema["required"]
        assert isinstance(required, list) and set(required) == keys
    page = _obj(schemas, "WatermarkedPage", "properties")
    assert page["bbox"] == {"$ref": SCHEMAS + "BoundingBox"}
    assert _obj(page, "page") == {"type": "integer", "minimum": 1}
    assert _obj(page, "imageBase64")["contentMediaType"] == "image/png"
    for shape in _obj(schemas, "BoundingBox", "properties").values():
        assert shape == {"type": "number", "minimum": 0, "maximum": 1}
    error = _obj(schemas, "ErrorResponse", "properties")
    codes = _obj(error, "code")["enum"]
    assert isinstance(codes, list) and set(codes) == {*ERRORS.values(), "STAGE_CONFLICT"}
    assert _obj(error, "detail")["additionalProperties"] is False
    fields = _obj(error, "detail", "properties", "field")["enum"]
    assert isinstance(fields, list) and set(fields) == PUBLIC_FIELDS


@pytest.mark.parametrize(
    ("anchor", "number", "top", "bottom"),
    [
        ("anchor-01", 1, 0.20, 0.26),
        ("anchor-02", 2, 0.10, 0.16),
    ],
)
def test_preview_examples(
    contract: dict[str, object], anchor: str, number: int, top: float, bottom: float
) -> None:
    import pymupdf

    success = _obj(contract, "paths", PREVIEW, "get", "responses", "200")
    content = _obj(success, "content", "application/json")
    assert content["schema"] == {"$ref": SCHEMAS + "WatermarkedPage"}
    assert set(_obj(content, "examples")) == {"anchor-01", "anchor-02"}
    page = _obj(content, "examples", anchor, "value").copy()
    encoded = page.pop("imageBase64")
    assert isinstance(encoded, str)
    pixels = base64.b64decode(encoded, validate=True)
    assert pixels.startswith(b"\x89PNG\r\n\x1a\n")
    decode: Callable[[bytes], pymupdf.Pixmap] = pymupdf.Pixmap
    image = decode(pixels)
    assert (image.width, image.height) == (400, 500)
    assert page == {
        "anchorId": anchor,
        "page": number,
        "revision": 1,
        "bbox": {"x0": 0.08, "y0": top, "x1": 0.92, "y1": bottom},
    }


@pytest.mark.parametrize(
    ("endpoint", "status"), [("/health", "503"), *((PREVIEW, status) for status in ERRORS)]
)
def test_error_example(contract: dict[str, object], endpoint: str, status: str) -> None:
    response = _obj(contract, "paths", endpoint, "get", "responses", status)
    content = _obj(response, "content", "application/json")
    assert content["schema"] == {"$ref": SCHEMAS + "ErrorResponse"}
    error = _obj(content, "example")
    assert set(error) == FIELD_SETS["ErrorResponse"]
    assert error["code"] == ERRORS[status]
    assert error["detail"] == ({"field": "revision"} if status == "422" else {})
    message = error["message"]
    assert isinstance(message, str) and "请" in message
    assert not any(ch.isascii() and ch.isalnum() for ch in message)


# 编译双向约束，避免仅检查名称存在，漏掉可选字段、扩大的联合类型或错误路径。
TYPE_PROBE = """
import type { paths, components } from './apiTypes'
type Equal<L, R> = [L, R] extends [R, L] ? true : false
type Check<T extends true> = T
type Schemas = components['schemas']
type Preview = paths['/api/projects/{id}/previews']['get']
type Params = Preview['parameters']
type Health = paths['/health']['get']['responses']
type Result = Preview['responses']
type Page = {
    anchorId: string, revision: number, page: number, imageBase64: string,
    bbox: { x0: number, y0: number, x1: number, y1: number }
}
type Failure = {
    code: 'UNAUTHENTICATED' | 'FORBIDDEN' | 'STALE_VERSION' |
          'STAGE_CONFLICT' | 'INVALID_REQUEST' | 'SERVICE_UNAVAILABLE',
    message: string, detail: { field?: 'id' | 'anchorId' | 'revision' }
}
type Tests = [
    Check<Equal<Params['path'], { id: string }>>,
    Check<Equal<Params['query'], { anchorId: string, revision: number }>>,
    Check<Equal<keyof Result, 200 | 401 | 403 | 409 | 422 | 503>>,
    Check<Equal<keyof Health, 200 | 503>>,
    Check<Equal<Health[200]['content']['application/json'], { status: 'ok' }>>,
    Check<Equal<Health[503]['content']['application/json'], Failure>>,
    Check<Equal<keyof Schemas['WatermarkedPage'], keyof Page>>,
    Check<Equal<Schemas['WatermarkedPage'], Page>>,
    Check<Equal<Schemas['ErrorResponse'], Failure>>,
    Check<Equal<Result[200]['content']['application/json'], Page>>,
    Check<Equal<Result[401|403|409|422|503]['content']['application/json'], Failure>>
]
"""


def test_generated_types(tmp_path: Path, contract: dict[str, object]) -> None:
    generated = WEB / "src/adapters/apiTypes.ts"
    compiler = WEB / "node_modules/.bin/tsc"
    assert generated.is_file(), "缺少 OpenAPI 生成类型"
    assert compiler.is_file(), "缺少锁版 TypeScript 编译器"
    (tmp_path / "apiTypes.ts").write_bytes(generated.read_bytes())
    (tmp_path / "probe.ts").write_text(TYPE_PROBE, encoding="utf-8")
    result = subprocess.run(
        [str(compiler), "--noEmit", "--strict", "--target", "es2022", "probe.ts"],
        cwd=tmp_path,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, "生成类型未满足预览、健康检查或错误结构约定"
