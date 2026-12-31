# 在业务 FastAPI 所生成的文档上补齐错误、会话条件与脱敏响应样例。
# 不读取真实记录、不另建路由，也不改变独立的 M0 预览契约。
from fastapi import FastAPI

from apps.api.routers.author_contract import AUTHORING
from apps.api.routers.errors import MESSAGES, MODEL_MESSAGES, SHEET_FIELDS, SHEET_MESSAGE
from apps.api.routers.layout_contract import examples as layout_examples
from apps.api.routers.layout_contract import layout_descriptions
from apps.api.routers.match_contract import MATCHES
from apps.api.routers.online_contract import CHAT, WRITES
from apps.api.routers.online_contract import EXAMPLES as ONLINE
from apps.api.routers.review_contract import DOWNLOAD
from apps.api.routers.review_contract import EXAMPLES as REVIEWS
from apps.api.routers.sessions import COOKIE
from apps.api.routers.tender_contract import examples as tender_examples
from apps.api.services.access import Code

_MEMBER = {
    "id": "00000000-0000-4000-8000-000000000001",
    "alias": "内部成员一",
    "expiresAt": "2030-01-01T01:00:00Z",
}
_PROJECT = {
    "id": 1,
    "title": "示例投标项目",
    "revision": 1,
    "status": "drafting",
    "stage": 1,
    "deadline": "2030-02-01T01:00:00Z",
    "states": ["locked"] * 6,
    "risks": None,
}
_READY = {**_PROJECT, "states": ["not_started", *(["locked"] * 5)]}
_JOB = {
    "id": 1,
    "project": 1,
    "revision": 1,
    "kind": "project_init",
    "status": "queued",
    "progress": 0,
    "step": "等待处理",
    "expired": False,
    "current": True,
}
_RECORD = {
    "id": 1,
    "at": "2030-01-01T00:00:00Z",
    "alias": "内部成员一",
    "action": "新建项目",
    "target": "项目 1",
    "result": "成功",
    "model": None,
}
_PROJECTS = "/api/projects"
_ITEM = _PROJECTS + "/{identifier}"
_JOBS = "/api/jobs"
_JOB_ITEM = _JOBS + "/{identifier}"
_MODES = "/api/settings/offline-modes"
_ASSISTANT = _ITEM + "/assistant-requests"
_EXAMPLES: dict[tuple[str, str], object] = {
    **ONLINE,
    ("get", "/health"): {"status": "ok"},
    ("post", "/login"): _MEMBER,
    ("get", "/api/sessions/current"): _MEMBER,
    ("get", _PROJECTS): [_PROJECT],
    ("post", _PROJECTS): {"id": 1, "revision": 1, "job": 1},
    ("get", _ITEM): _PROJECT,
    ("get", _ITEM + "/stages/{number}"): _READY,
    ("post", _ASSISTANT): {"job": 1},
    ("get", _MODES): {"revision": 0, "offline": True, "connected": False},
    ("put", _MODES): {"revision": 1},
    ("get", "/api/settings/records"): [_RECORD],
    ("get", _JOBS): [_JOB],
    ("get", _JOB_ITEM): _JOB,
    ("post", _JOB_ITEM + "/retries"): {"id": 1, "revision": 4},
    ("post", _JOB_ITEM + "/cancellations"): {"id": 1, "revision": 2},
}
_ASSETS = "/api/knowledge-assets"
_HISTORY = "/api/history-bids"
_RULES = "/api/settings/rules"
_STATS = {"total": 1, "warnings": 0, "won": 0, "submitted": 0, "lost": 0}
_ASSET = {
    "id": 1,
    "revision": 1,
    "title": "示例证书",
    "status": "pending_review",
    "job": 11,
    "pages": 2,
    "category": "qualification",
    "fields": [
        {"name": "code", "value": "CERT-01", "confidence": "84.99", "page": 1, "low": True},
        {"name": "issuer", "value": "示例机构", "confidence": "85.00", "page": 1, "low": False},
        {"name": "expires", "value": "2030-01-02", "confidence": "95.00", "page": 2, "low": False},
    ],
    "risk": "review",
    "missing": [],
    "expiry": "valid",
}
_BID = {
    "id": 2,
    "revision": 1,
    "title": "示例历史投标书",
    "source": "local_upload",
    "outcome": "submitted",
    "bidCode": "B-01",
    "submittedAt": "2026-01-01",
    "status": "ready",
    "job": 12,
    "pages": 1,
    "sanitized": True,
    "blocks": [{"chapter": "第1章", "text": "按【项目名称】要求交付。", "page": 1}],
}
_EXAMPLES.update(
    {
        ("get", _ASSETS): {"items": [_ASSET], "stats": dict(_STATS, warnings=1)},
        ("get", _HISTORY): {"items": [_BID], "stats": dict(_STATS, submitted=1)},
        ("get", _RULES): {
            "revision": 0,
            "certWarnDays": 60,
            "starSymbols": ["*", "★", "▲"],
            "limitWarnPct": "95",
            "requiredContractPages": ["stamp", "date", "scope"],
        },
        ("put", _RULES): {"revision": 1},
        ("get", "/api/retrievals"): [
            {
                "kind": "history",
                "id": 2,
                "revision": 1,
                "page": 1,
                "text": "按【项目名称】要求交付。",
            }
        ],
    }
)
_PNG = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
_TENDERS = tender_examples(_PNG)
_EXAMPLES.update(_TENDERS)
_EXAMPLES.update(MATCHES)
_EXAMPLES.update(AUTHORING)
_LAYOUTS = layout_examples(_PNG)
_EXAMPLES.update(_LAYOUTS)
_EXAMPLES.update(REVIEWS)
for _path, _row in ((_ASSETS, _ASSET), (_HISTORY, _BID)):
    _detail = _path + "/{identifier}"
    _EXAMPLES["get", _detail] = _row
    _EXAMPLES["get", _detail + "/previews"] = {
        "id": _row["id"],
        "revision": 1,
        "page": 1,
        "imageBase64": _PNG,
    }
    _EXAMPLES["post", _path] = {"id": _row["id"], "revision": 1, "job": _row["job"]}
    _EXAMPLES["patch", _detail] = {"id": _row["id"], "revision": 2, "job": 13}
    _EXAMPLES["delete", _detail] = {"id": _row["id"], "revision": 3}

_ERROR = {
    "type": "object",
    "additionalProperties": False,
    "required": ["code", "message", "detail"],
    "properties": {
        "code": {"type": "string", "enum": [code.value for code in Code]},
        "message": {"type": "string"},
        "detail": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "row": {"type": "integer", "minimum": 1, "maximum": 1002},
                "field": {"type": "string", "enum": list(SHEET_FIELDS)},
            },
            "oneOf": [{"maxProperties": 0}, {"required": ["row", "field"]}],
        },
    },
}


def _tender_errors(method: str, path: str) -> list[Code]:
    if (method, path) in REVIEWS or path == DOWNLOAD:
        base = [Code.STALE, Code.STAGE, Code.REVIEW, Code.EXPORT]
        return [*base, Code.LAYOUT, Code.AUTHORING, Code.MATCH, Code.JOB]
    codes = [Code.STALE, Code.TENDER, Code.STAGE] if (method, path) in _TENDERS else []
    if (method, path) in _LAYOUTS or path.endswith(
        ("/draft-exports", "/stages/{number}/confirmations")
    ):
        codes.extend([Code.LAYOUT, Code.STAGE, Code.STALE, Code.AUTHORING, Code.MATCH, Code.JOB])
    if (method, path) in AUTHORING or path.endswith("/confirmations"):
        codes.extend([Code.AUTHORING, Code.STAGE, Code.STALE, Code.MATCH, Code.JOB])
    if (method, path) in MATCHES or path.endswith("/confirmations"):
        codes.extend([Code.STAGE, Code.STALE, Code.MATCH, Code.JOB])
    if path.endswith(("/prices", "/price-imports")):
        codes.extend([Code.FORMAT, Code.SIZE])
    if method == "post" and path in {_PROJECTS, _ITEM + "/tender-documents", _ITEM + "/addenda"}:
        codes.extend([Code.FORMAT, Code.SIZE, Code.JOB])
    return codes


def _codes(method: str, path: str) -> list[Code]:
    codes = [Code.DENIED, Code.BAD, Code.OFFLINE]
    if path == CHAT:
        codes.extend([Code.BUSY, Code.STAGE, Code.MATCH, Code.AUTHORING, Code.LAYOUT, Code.EXPORT])
    if path == "/login":
        codes.extend([Code.LOGIN, Code.BUSY])
    elif path != "/health":
        codes.append(Code.SESSION)
    codes.extend(_tender_errors(method, path))
    if path.endswith("/previews"):
        codes.append(Code.STALE)
    if method in {"post", "patch", "delete"} and path.startswith((_ASSETS, _HISTORY)):
        codes.extend([Code.FORMAT, Code.SIZE, Code.JOB])
    if method in {"post", "put", "patch", "delete"} and path != "/login":
        codes.append(Code.DUPLICATE)
        if path != _PROJECTS:
            codes.append(Code.STALE)
    if "/stages/" in path or path == _ASSISTANT:
        codes.append(Code.STAGE)
    if path.startswith(_JOB_ITEM + "/"):
        codes.append(Code.JOB)
    return codes


def _failures(method: str, path: str) -> dict[str, object]:
    examples: dict[int, dict[str, object]] = {}
    for code in _codes(method, path):
        status, message = MESSAGES[code]
        message = MODEL_MESSAGES.get(code, message) if path == CHAT else message
        value: dict[str, object] = {"code": code.value, "message": message, "detail": {}}
        examples.setdefault(status, {})[code.value] = {"value": value}
    if path.endswith(("/prices", "/price-imports")):
        examples[422]["SHEET_ROW"] = {
            "value": {
                "code": Code.BAD.value,
                "message": SHEET_MESSAGE,
                "detail": {"row": 2, "field": "qty"},
            }
        }
    return {
        str(status): {
            "description": "业务校验或服务异常。请按返回的中文提示处理。",
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/BusinessError"},
                    "examples": samples,
                }
            },
        }
        for status, samples in examples.items()
    }


def describe(application: FastAPI) -> None:
    """输入已装配的工作台，缓存含样例的正式业务契约。路由未配置样例时抛 KeyError。"""
    spec = application.openapi()
    components = spec["components"]
    components["securitySchemes"] = {
        "WorkbenchSession": {
            "type": "apiKey",
            "in": "cookie",
            "name": COOKIE,
            "description": "仅通过同源登录签发 HttpOnly、SameSite=Lax 会话。成员须仍有效。",
        }
    }
    schemas = components["schemas"]
    for name in ("HTTPValidationError", "ValidationError"):
        schemas.pop(name, None)
    schemas["BusinessError"] = _ERROR
    layout_descriptions(schemas)
    schemas["States"].update(minItems=6, maxItems=6)
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            if path not in {"/health", "/login"}:
                operation["security"] = [{"WorkbenchSession": []}]
            if method in {"post", "put", "patch", "delete"}:
                operation["description"] += " 仅接受本工作台同源请求，须带 Origin。"
            if method in {"post", "put"} and path in WRITES:
                operation["requestBody"]["content"]["application/json"]["example"] = WRITES[path]
            responses = operation["responses"]
            responses.update(_failures(method, path))
            _success(method, path, responses)
    application.openapi_schema = spec


def _success(method: str, path: str, responses: dict[str, dict[str, object]]) -> None:
    for status, entry in responses.items():
        if not status.startswith("2") or status == "204":
            continue
        content = entry["content"]
        if not isinstance(content, dict):
            raise ValueError("接口响应缺少内容类型。")
        if path == DOWNLOAD:
            entry["description"] = "仅当前已发布的选定格式，附件下载，禁止缓存。"
            continue
        if path.endswith("/draft-exports"):
            entry["description"] = "仅供内部核对的逐页水印 DOCX。"
            continue
        content["application/json"]["example"] = _EXAMPLES[method, path]
        if path == _ASSISTANT:
            entry["description"] = "预留成功格式。M1 不开放技能，当前调用仅返回拒绝。"
