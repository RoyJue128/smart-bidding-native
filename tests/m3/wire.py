"""解码阶段一的公开响应，校验文档、任务和项目版本的关联。
只使用真实回环接口，任何非预期字段、未完成任务或异步错版均失败。
"""

from base64 import b64encode
from decimal import Decimal
from time import monotonic, sleep
from typing import Literal

import httpx
from pydantic import Field, PositiveInt

from apps.api.domain.records import Job
from tests.m1.scenarios import JOB, JOBS, PROJECTS
from tests.m2.materials import Upload
from tests.m2.wire import JOB_SECONDS, Change, Form, Public, Receipt, read, request

CHOOSE = "choose_package"
LOCKED = ["locked"] * 6
MINIMUM = Decimal("85")
SCAN = "tender_scan"
PACKAGE = "tender_package"
ADDENDUM = "tender_addendum"
type Verb = Literal["add", "delete", "replace", "uncertain"]


class Box(Public):
    x0: float = Field(ge=0, lt=1)
    y0: float = Field(ge=0, lt=1)
    x1: float = Field(gt=0, le=1)
    y1: float = Field(gt=0, le=1)


class Clause(Public):
    id: str = Field(min_length=1)
    anchorId: str = Field(min_length=1)
    document: PositiveInt
    chapter: str
    number: str
    page: PositiveInt | None
    bbox: Box | None
    uncertain: bool
    package: str
    table: str
    section: str = Field(pattern=r"^sec-(0[1-9]|1[012])$")
    confidence: str | None
    risk: Literal["red", "amber", "green"]
    critical: bool
    star: bool
    source: Literal["rule", "ai"]
    text: str
    original: str
    confirmed: bool
    template: str
    fields: list[str]
    isolated: bool = False
    fallback: bool = False

    @property
    def manual(self) -> bool:
        value = Decimal(self.confidence) if self.confidence is not None else None
        assert value is None or Decimal(0) <= value <= Decimal(100)
        return (
            self.isolated
            or self.fallback
            or self.uncertain
            or self.critical
            or self.star
            or self.risk == "red"
            or value is None
            or value < MINIMUM
        )


class Tables(Public):
    metadata: list[Clause]
    redlines: list[Clause]
    scoring: list[Clause]
    qualification: list[Clause]
    supply: list[Clause]
    templates: list[Clause]

    def groups(self) -> dict[str, list[Clause]]:
        """按六个独立的契约字段取行，未定义的表拒绝加载。"""
        return {
            "metadata": self.metadata,
            "redlines": self.redlines,
            "scoring": self.scoring,
            "qualification": self.qualification,
            "supply": self.supply,
            "templates": self.templates,
        }


class Difference(Public):
    action: Verb
    before: Clause | None
    after: Clause | None


class Package(Public):
    ref: str
    name: str


class State(Change):
    status: str
    job: PositiveInt | None
    packages: list[Package]
    package: str
    tenderCode: str
    maxBidLimitWan: str | None
    states: list[str] = Field(min_length=6, max_length=6)
    tables: Tables
    changes: list[Difference]

    @property
    def rows(self) -> list[Clause]:
        return [row for group in self.tables.groups().values() for row in group]

    def one(self, token: str) -> Clause:
        """定位预标的唯一原文行；重复或缺失即失败。"""
        matches = [row for row in self.rows if token in row.original.replace(" ", "")]
        assert len(matches) == 1
        return matches[0]


class Review(Change):
    accepted: int = Field(ge=0)
    skipped: int = Field(ge=0)


class Advance(Change):
    stage: PositiveInt


def route(item: Change, suffix: str) -> str:
    """按当前项目和操作生成相对路由，地址由回环夹具固定。"""
    return f"{PROJECTS}/{item.id}/{suffix}"


def upload(file: Upload, revision: int = 0, **fields: object) -> Form:
    """将内存 PDF 或 DOCX 封装为版本化上传请求，不携带身份信息。"""
    frame = {"name": file.name, "mime": file.mime, "contentBase64": b64encode(file.body).decode()}
    return request(revision, file=frame, **fields)


def tables(client: httpx.Client, item: Change) -> State:
    """获取指定项目和版本并验证表与行归属，错版、跨包或重复行失败。"""
    state = read(client.get(route(item, "tables"), params={"revision": item.revision}), State)
    assert (state.id, state.revision) == (item.id, item.revision)
    assert all(row.table == name for name, group in state.tables.groups().items() for row in group)
    assert all(row.package in {"", state.package} for row in state.rows)
    assert len({row.id for row in state.rows}) == len(state.rows)
    return state


def wait(client: httpx.Client, ticket: Receipt, kind: str, status: str = "succeeded") -> Job:
    """按原回执等到预期终态；错误任务、非预期中止或超时均失败。"""
    deadline = monotonic() + JOB_SECONDS
    while monotonic() < deadline:
        reply = client.get(f"{JOBS}/{ticket.job}")
        assert reply.status_code == 200
        job = JOB.validate_json(reply.content)
        assert (job.id, job.project, job.kind) == (ticket.job, ticket.id, kind)
        if job.status == status:
            assert status != "succeeded" or job.progress == 100
            return job
        assert job.status in {"queued", "running"}
        sleep(0.2)
    raise AssertionError("拆解任务未按期结束")


def finish(client: httpx.Client, ticket: Receipt, kind: str) -> State:
    """任务完成后必须仍是同项目同版本，异步发布不得重复加版。"""
    wait(client, ticket, kind)
    state = tables(client, ticket)
    assert state.job == ticket.job
    return state


def select(client: httpx.Client, state: State, package: str) -> State:
    """从选包检查点只选一个包，等待真实拆解并返回首版公开条款。"""
    assert state.status == CHOOSE and not state.rows and not state.package
    assert state.states == LOCKED and package in {item.ref for item in state.packages}
    form = request(state.revision, package=package)
    result = read(client.post(route(state, "packages"), json=form), Receipt, 202)
    assert result.id == state.id and result.revision == state.revision + 1
    ready = finish(client, result, PACKAGE)
    assert ready.status == "ready" and ready.package == package and ready.rows
    assert ready.states == ["not_started", *LOCKED[1:]]
    return ready
