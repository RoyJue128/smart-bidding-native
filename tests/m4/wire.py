"""以独立的公开模型读阶段二接口，严格校验版本、包号与金额表示。
只接收测试栈回环响应，字段多余、缺失或类型错误均失败。
"""

from typing import Literal

import httpx
from pydantic import Field, NonNegativeInt, PositiveInt

from tests.m1.scenarios import PROJECTS
from tests.m2.wire import Change, Form, Public, Receipt, denied, read, request
from tests.m3.materials import CLOSE
from tests.m3.projects import locked
from tests.m3.review import advance
from tests.m3.wire import SCAN, finish, route, select, upload, wait
from tests.m4.materials import tender

CUTOFF = "2026-05-06T16:00:00+08:00"
RECALC = "match-recalculations"
STAGE = "stages/2/confirmations"
type Risk = Literal["red", "amber", "green"]


class Row(Public):
    itemName: str
    qty: str
    unitPriceWan: str
    role: Literal["whole", "part", "item"]


class Parameter(Public):
    key: str
    value: str


class Offer(Public):
    rows: list[Row]
    parameters: list[Parameter]
    omittedWan: str
    roundingAccepted: bool


class Totals(Public):
    subtotalsWan: list[str]
    totalWan: str
    partsWan: str
    ratio: str | None
    limitWan: str | None
    roundingRequired: bool


class Saved(Change):
    totals: Totals


class Preview(Public):
    revision: PositiveInt
    ruleVersion: NonNegativeInt
    offer: Offer
    totals: Totals
    previewHash: str = Field(pattern=r"^[a-f0-9]{64}$")


class Trial(Public):
    benchmarkWan: str
    deviationPct: str
    score: str
    hypothetical: bool


class Source(Change):
    kind: Literal["asset", "history"]
    page: PositiveInt


class Finding(Public):
    id: str
    anchorId: str
    group: Literal["qualification", "redlines", "scoring", "technical", "pricing"]
    rule: str
    risk: Risk
    reason: str = Field(min_length=1)
    missing: list[str]
    evidence: list[Source]
    candidates: list[Source]
    advice: str
    fallback: bool = False


class Decision(Public):
    finding: str
    action: Literal["added_asset", "referenced_history", "deferred", "manual_note"]
    reason: str
    source: Source | None
    reviewStage: Literal[0, 6]


class Outcome(Change):
    risk: Risk
    reviewStage: Literal[0, 6]


class Match(Change):
    ruleVersion: NonNegativeInt
    package: str
    status: Literal["empty", "processing", "ready", "confirmed", "stale"]
    job: PositiveInt | None
    states: list[str] = Field(min_length=6, max_length=6)
    offer: Offer
    totals: Totals
    materials: list[Form]
    findings: list[Finding]
    decisions: list[Decision]
    performanceScore: str
    deduction: str

    def finding(self, rule: str, risk: Risk) -> Finding:
        """取某规则的预标风险。没有该组合即失败。"""
        rows = [item for item in self.findings if item.rule == rule and item.risk == risk]
        assert rows, rule
        return rows[0]

    def form(self, **fields: object) -> Form:
        """生成对应当前版本和规则版的独立操作。"""
        return request(self.revision, ruleVersion=self.ruleVersion, **fields)


def fetch(client: httpx.Client, item: Change) -> Match:
    """按指定项目版本取匹配结果，只能看到人工选定的一包。"""
    reply = client.get(route(item, "matches"), params={"revision": item.revision})
    result = read(reply, Match)
    assert (result.id, result.revision, result.package) == (item.id, item.revision, "1")
    assert len({r.id for r in result.findings}) == len(result.findings)
    return result


def project(client: httpx.Client, title: str, *, future: bool = False) -> Match:
    """真实新建、解析、选包、人工逐条确认。另建未来截止日对照用于补遗和到期筛选。"""
    form = upload(
        tender(), title=title, deadline=CLOSE if future else CUTOFF, maxBidLimitWan="488.00"
    )
    ticket = read(client.post(PROJECTS, json=form), Receipt, 202)
    parsed = select(client, finish(client, ticket, SCAN), "1")
    assert parsed.one("488万元").package == "1"
    assert not any("165万元" in row.original for row in parsed.rows)
    locked(client, parsed, 2)
    denied(
        client.get(route(parsed, "matches"), params={"revision": parsed.revision}),
        409,
        "STAGE_CONFLICT",
    )
    confirmed = advance(client, parsed)
    locked(client, confirmed, 3)
    match = fetch(client, confirmed)
    assert match.status == "empty" and match.job is None
    assert not match.findings and not match.materials and not match.decisions
    assert not match.offer.rows and not match.offer.parameters
    assert match.totals.totalWan == match.performanceScore == match.deduction == "0.00"
    assert match.totals.ratio is None
    return match


def recalculate(client: httpx.Client, item: Match, **fields: object) -> Match:
    """等待实际任务发布。复用同一请求号只允许返回原任务且只推进一个版本。"""
    form = item.form(**fields)
    endpoint = route(item, RECALC)
    result = read(client.post(endpoint, json=form), Receipt, 202)
    assert read(client.post(endpoint, json=form), Receipt, 202) == result
    assert (result.id, result.revision) == (item.id, item.revision + 1)
    wait(client, result, "match_recalculate")
    current = fetch(client, result)
    assert current.status == "ready" and current.job == result.job
    return current
