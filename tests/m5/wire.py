"""以独立响应模型校验公开契约、组织、项目及指定的当前版本。
只使用测试栈返回的相对路径，不保存或打印正文、会话及材料内容。
"""

from typing import Literal

import httpx
from pydantic import Field, NonNegativeInt, PositiveInt

from tests.m2.service import Group
from tests.m2.wire import Change, Public, read, request
from tests.m3.wire import Advance, route
from tests.m4.wire import Source

OUTLINE = "outlines/1"
PLAN = "outline-plans"
SECTIONS = "sections"
CONFLICT = "AUTHORING_CONFLICT"
STALE = "STALE_VERSION"
type Mode = Literal["text", "template", "opening", "details", "business", "technical", "key"]


class Coverage(Public):
    total: NonNegativeInt
    covered: NonNegativeInt
    percent: str
    missing: list[str]
    mandatoryMissing: list[str]
    emptyTitles: list[str]
    ready: bool


class Score(Public):
    anchorId: str
    title: str


class Node(Public):
    id: str
    parent: str
    title: str
    scores: list[str]
    assets: list[Source]
    anchor: str
    mode: Mode
    mandatory: bool


class Chapter(Node):
    version: NonNegativeInt
    human: str
    draft: str
    confirmed: bool
    history: list[Source]
    hints: list[str]
    placeholders: list[str]
    fields: list[str]
    fallback: bool = False


class Page(Change):
    package: Literal["1"]
    status: Literal["empty", "processing", "ready", "confirmed", "stale"]
    job: PositiveInt | None
    states: list[str] = Field(min_length=6, max_length=6)


class Outline(Page):
    nodes: list[Node]
    scores: list[Score]
    assets: list[Source]
    coverage: Coverage
    fallback: bool = False


class Book(Page):
    sections: list[Chapter]
    totalWan: str
    rmbUpper: str

    def one(self, key: str) -> Chapter:
        """按稳定代号取唯一章节。禁止用相似标题替代。"""
        [item] = [chapter for chapter in self.sections if chapter.id == key]
        return item


class Snapshot(Public):
    version: PositiveInt
    text: str
    digest: str = Field(pattern="^[a-f0-9]{64}$")


class History(Public):
    id: str
    revision: PositiveInt
    versions: list[Snapshot]


class Saved(Change):
    version: PositiveInt


class Mapped(Change):
    coverage: Coverage


def outline(client: httpx.Client, item: Change) -> Outline:
    """按项目版本读取大纲。响应不得混入其他版本或包。"""
    result = read(client.get(route(item, OUTLINE), params={"revision": item.revision}), Outline)
    assert (result.id, result.revision) == (item.id, item.revision)
    assert len({node.id for node in result.nodes}) == len(result.nodes)
    return result


def book(client: httpx.Client, item: Change) -> Book:
    """读回同一包的全部章节，重复章节和缺失章节均拒绝。"""
    result = read(client.get(route(item, SECTIONS), params={"revision": item.revision}), Book)
    assert (result.id, result.revision) == (item.id, item.revision)
    assert len({part.id for part in result.sections}) == len(result.sections) > 0
    return result


def versions(client: httpx.Client, item: Book, key: str) -> list[Snapshot]:
    """以公开契约核对版本顺序，禁止跳号。"""
    path = route(item, f"sections/{key}/versions")
    loaded = read(client.get(path, params={"revision": item.revision}), History)
    assert (loaded.id, loaded.revision) == (key, item.revision)
    assert [v.version for v in loaded.versions] == list(range(1, item.one(key).version + 1))
    return loaded.versions


def confirm(group: Group, item: Page, number: int) -> Advance:
    """人工确认指定阶段，以另一成员复读下阶段的 API 和直达页。"""
    url = route(item, f"stages/{number}/confirmations")
    ack = read(group.first.post(url, json=request(item.revision, confirmed=True)), Advance)
    assert (ack.id, ack.revision, ack.stage) == (item.id, item.revision + 1, number + 1)
    next_url = route(item, f"stages/{number + 1}")
    assert group.peer.get(next_url).status_code == 200
    assert group.peer.get(next_url.removeprefix("/api")).status_code == 200
    return ack
