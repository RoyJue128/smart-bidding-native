"""通过真实 HTTP 验证 M2 公开字段和同一请求的回执。
不得从响应推导预期值，不接收私桶键、原件地址或身份字段。
"""

from base64 import b64decode, b64encode
from collections.abc import Callable
from time import monotonic, sleep
from typing import Literal
from uuid import uuid4

import httpx
import pymupdf
from pydantic import BaseModel, ConfigDict, NonNegativeInt, PositiveInt, TypeAdapter

from apps.api.domain.records import Job, Record
from tests.m2.materials import Upload

ASSETS = "/api/knowledge-assets"
HISTORY = "/api/history-bids"
RULES = "/api/settings/rules"
SEARCH = "/api/retrievals"
LOGS = "/api/settings/records"
JOB = TypeAdapter(Job)
RECORDS = TypeAdapter(list[Record])
JOB_SECONDS = 180
type Form = dict[str, object]


class Public(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Change(Public):
    id: PositiveInt
    revision: PositiveInt


class Receipt(Change):
    job: PositiveInt


class Field(Public):
    name: str
    value: str
    confidence: str | None
    page: PositiveInt


class Review(Field):
    low: bool


class Summary(Public):
    total: NonNegativeInt
    warnings: NonNegativeInt
    won: NonNegativeInt
    submitted: NonNegativeInt
    lost: NonNegativeInt


class Entry(Receipt):
    title: str
    status: Literal["processing", "pending_review", "indexing", "ready", "blocked"]
    pages: NonNegativeInt


class Asset(Entry):
    category: Literal["company", "qualification", "contract", "product", "template"]
    fields: list[Review]
    risk: Literal["expired", "expiring", "missing", "review", "valid"]
    missing: list[Literal["stamp", "date", "scope"]]
    expiry: Literal["expired", "expiring", "valid", "unknown"] | None


class Block(Public):
    chapter: str
    text: str
    page: PositiveInt


class Bid(Entry):
    source: Literal["system_archive", "local_upload"]
    outcome: Literal["won", "submitted", "lost"]
    bidCode: str
    submittedAt: str | None
    sanitized: bool
    blocks: list[Block]


class Listing[T: Entry](Public):
    items: list[T]
    stats: Summary


class Preview(Change):
    page: PositiveInt
    imageBase64: str


class Hit(Change):
    kind: Literal["asset", "history"]
    page: PositiveInt
    text: str


class Problem(Public):
    code: str
    message: str
    detail: dict[str, object]


class Rules(Public):
    revision: NonNegativeInt
    certWarnDays: int
    starSymbols: list[str]
    limitWarnPct: str
    requiredContractPages: list[str]


def request(revision: int = 0, **changes: object) -> Form:
    """返回带新请求号和期望版本的修改表单，固定测试字段不含凭证。"""
    return {"requestId": str(uuid4()), "revision": revision, **changes}


def upload(document: Upload, title: str, revision: int = 0, **fields: object) -> Form:
    """将内存文件编码为业务上传表单，不向外部服务发送。"""
    file = {
        "name": document.name,
        "mime": document.mime,
        "contentBase64": b64encode(document.body).decode("ascii"),
    }
    return request(revision, title=title, file=file, **fields)


def read[T: Public](reply: httpx.Response, schema: type[T], status: int = 200) -> T:
    """给出预期状态和公开模型，返回严格解码结果，额外字段或状态不符即失败。"""
    assert reply.status_code == status
    assert reply.headers["content-type"].startswith("application/json")
    return schema.model_validate_json(reply.content)


def denied(reply: httpx.Response, status: int, code: str) -> None:
    """按指定状态和业务码核对拒绝，缺提示或响应体多出内部字段均失败。"""
    error = read(reply, Problem, status)
    assert error.code == code and error.message and not error.detail


def wait(client: httpx.Client, item: Receipt) -> None:
    """等待本次真实队列任务成功，失败、取消、任务错配和超时均停止。"""
    deadline = monotonic() + JOB_SECONDS
    while monotonic() < deadline:
        reply = client.get(f"/api/jobs/{item.job}")
        assert reply.status_code == 200
        job = JOB.validate_json(reply.content)
        assert job.id == item.job and job.project is None
        if job.status == "succeeded":
            assert job.progress == 100
            return
        assert job.status in {"queued", "running"}
        sleep(0.2)
    raise AssertionError("资料任务未按时完成")


def write(client: httpx.Client, url: str, form: Form, method: str = "POST") -> Receipt:
    """提交一次修改并返回任务回执，缺版本递增或状态偏差时失败。"""
    result = read(client.request(method, url, json=form), Receipt, 202)
    revision = form["revision"]
    assert type(revision) is int and result.revision == revision + 1
    return result


def hits(client: httpx.Client, term: str, kind: str, limit: int = 10) -> list[Hit]:
    """从实际检索接口返回已校验命中，超限、跨类或返回非公开结构时失败。"""
    reply = client.get(SEARCH, params={"keyword": term, "kind": kind, "limit": limit})
    assert reply.status_code == 200
    rows = TypeAdapter(list[Hit]).validate_json(reply.content)
    assert len(rows) <= limit and all(kind in {"all", row.kind} for row in rows)
    return rows


def check_footer(content: bytes, alias: str, page: int) -> None:
    """独立渲染本轮授权别名及页号，比较页脚深色字形。仅在预标白底样本上使用。"""
    decode: Callable[[bytes], pymupdf.Pixmap] = pymupdf.Pixmap
    start: Callable[[], pymupdf.Document] = pymupdf.open
    actual = decode(content)
    height = 42
    assert actual.n == 3 and actual.height > height
    with start() as template:
        region = template.new_page(width=actual.width, height=height)
        region.insert_text(
            (24, height - 14), f"{alias}  ·  第 {page} 页", fontname="china-s", fontsize=19
        )
        reference = region.get_pixmap(alpha=False)
        expected = bytes(reference.samples)[::3]
    observed = bytes(actual.samples)[-actual.stride * height :: 3]
    assert len(expected) == len(observed)
    # 比较字形掩码，容忍容器与宿主渲染的抗锯齿边缘差异。
    black = {i for i, value in enumerate(expected) if value < 128}
    pixels = {i for i, value in enumerate(observed) if value < 128}
    assert black and len(black & pixels) * 100 >= 95 * len(black | pixels)


def preview(client: httpx.Client, path: str, item: Receipt, number: int) -> bytes:
    """取指定版本的水印页并核对绑定，拒绝私桶地址和页码偏移。"""
    params = {"revision": item.revision, "page": number}
    reply = client.get(f"{path}/{item.id}/previews", params=params)
    frame = read(reply, Preview)
    assert (frame.id, frame.revision, frame.page) == (item.id, item.revision, number)
    assert "no-store" in reply.headers["cache-control"]
    content = b64decode(frame.imageBase64, validate=True)
    assert content.startswith(b"\x89PNG\r\n\x1a\n")
    return content
