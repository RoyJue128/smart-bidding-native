"""校验排版的公开数据形状和任务版本。请求只发往隔离栈的同源服务。
预览不得暴露原件或存储键，断言只通过本地入口输出失败位置。
"""

from base64 import b64decode
from dataclasses import asdict
from typing import Literal

import httpx
from pydantic import Field, NonNegativeInt, PositiveInt

from apps.api.domain.layouts import Layout
from tests.m2.materials import DOCX
from tests.m2.service import Group
from tests.m2.wire import Change, Form, Preview, Public, Receipt, denied, read, request
from tests.m3.wire import route, wait
from tests.m5.observations import recorded

LAYOUTS = "layouts"
PAGES = "layout-previews"
EXPORT = "draft-exports"
IGNORE = "layout-suggestions/ignore"
CONFIRM = "stages/5/confirmations"
JOB = "layout_render"
STALE = "STALE_VERSION"
CONFLICT = "LAYOUT_CONFLICT"


class Config(Public):
    marginTop: str = Field(pattern=r"^[1-5]\.[0-9]{2}$")
    fontLabel: Literal["宋体", "仿宋", "黑体"]
    lineHeight: Literal["1.25", "1.5", "1.75"]
    showSealBox: bool


class Suggestion(Public):
    source: Literal["local_rule"]
    reason: str = Field(min_length=1)
    config: Config


class Font(Public):
    selected: str
    actual: str
    substituted: bool | None
    required: list[str]
    message: str


class Page(Public):
    number: PositiveInt
    area: Literal["cover", "body", "attachment"]
    section: str
    asset: PositiveInt | None
    revision: PositiveInt | None
    sourcePage: PositiveInt | None


class Check(Public):
    key: str
    passed: bool


class Pair(Public):
    section: str
    kind: str
    row: NonNegativeInt
    column: NonNegativeInt
    before: str
    after: str
    added: NonNegativeInt
    deleted: NonNegativeInt


class Proof(Public):
    proofId: str = Field(pattern="^[0-9a-f]{64}$")
    added: NonNegativeInt
    deleted: NonNegativeInt
    passed: bool
    failures: list[str]
    comparisons: list[Pair]


class View(Change):
    package: Literal["1"]
    states: list[str] = Field(min_length=6, max_length=6)
    status: Literal["empty", "processing", "ready", "blocked", "stale", "confirmed"]
    job: PositiveInt | None
    config: Config
    suggestion: Suggestion | None
    font: Font
    pages: list[Page]
    checks: list[Check]
    proof: Proof | None


class Ignored(Change):
    ignored: Literal[True]


def view(client: httpx.Client, item: Change) -> View:
    """读取当前项目版的页面模型，验证任务号、阶段、证明和空态的关系。"""
    reply = client.get(route(item, LAYOUTS), params={"revision": item.revision})
    result = read(reply, View)
    assert (result.id, result.revision) == (item.id, item.revision)
    assert result.states[:4] == ["confirmed"] * 4
    assert (result.job is not None) == (result.status == "processing")
    if result.status in {"processing", "empty", "stale"}:
        assert result.proof is None and result.pages == []
    else:
        assert result.proof and result.proof.passed == (result.status != "blocked")
    return result


def submit(group: Group, item: View, config: Config, source: str = "manual") -> Receipt:
    """提交人工选择的版式，返回唯一持久任务。等待终态由场景控制。"""
    form = request(item.revision, source=source, config=config.model_dump())
    response = group.first.post(route(item, LAYOUTS), json=form)
    ticket = read(response, Receipt, 202)
    assert (ticket.id, ticket.revision) == (item.id, item.revision + 1)
    return ticket


def done(group: Group, ticket: Receipt, status: str = "ready") -> View:
    """只接受本次任务的成功终态，业务校验未通过应单独返回 blocked。"""
    wait(group.first, ticket, JOB)
    current = view(group.peer, ticket)
    assert current.status == status and current == view(group.first, ticket)
    return current


def check_proof(result: View, state: Layout) -> None:
    """逐项核对公开证明、页面顺序和数据库记录，禁止仅展示总数。"""
    proof = result.proof
    stored = state.proof
    assert proof and stored and proof.proofId == stored.digest
    assert result.status == state.status and tuple(proof.failures) == stored.failures
    assert result.font.selected == state.config.font_label == result.config.fontLabel
    assert result.font.actual == stored.actual_font
    assert proof.added == sum(pair.added for pair in proof.comparisons)
    assert proof.deleted == sum(pair.deleted for pair in proof.comparisons)
    assert [x.model_dump() for x in proof.comparisons] == [asdict(y) for y in stored.comparisons]
    for public, page in zip(result.pages, state.pages, strict=True):
        assert (public.area, public.number, public.section) == (
            page.area,
            page.number,
            "" if page.area == "attachment" and not page.attachment else page.section,
        )
        ref = page.attachment
        expected = (ref.asset, ref.revision, ref.page) if ref else (None, None, None)
        assert (public.asset, public.revision, public.sourcePage) == expected


def preview(group: Group, item: View, number: int) -> bytes:
    """仅允许同组织取给定版本的水印 PNG，不授予跨组织预览。"""
    path = route(item, PAGES)
    query = {"revision": item.revision, "page": number}
    denied(group.other.get(path, params=query), 403, "FORBIDDEN")
    response = group.first.get(path, params=query)
    image = read(response, Preview)
    assert "no-store" in response.headers["cache-control"]
    assert (image.id, image.revision, image.page) == (item.id, item.revision, number)
    raw = b64decode(image.imageBase64, validate=True)
    assert raw.startswith(b"\x89PNG\r\n\x1a\n")
    return raw


def draft(item: View, confirmed: bool = True) -> Form:
    """按该版证明构造草稿请求，不与阶段确认共用请求号。"""
    assert item.proof
    return request(item.revision, proofId=item.proof.proofId, confirmed=confirmed)


def download(group: Group, item: View) -> bytes:
    """二次确认导出须留下业务审计。只返回内存文件，禁止外链。"""
    path = route(item, EXPORT)
    form = draft(item)
    denied(group.other.post(path, json=form), 403, "FORBIDDEN")
    response = group.first.post(path, json=form)
    assert response.status_code == 200 and response.headers["content-type"].split(";")[0] == DOCX
    assert "no-store" in response.headers["cache-control"] and "location" not in response.headers
    recorded(group, form)
    return response.content
