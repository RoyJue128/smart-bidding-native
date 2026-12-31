"""从同源响应解码终审、决定与归档，逐条独立计算状态统计。
不以简报、按钮文案或单个成功码代替当前快照和项目版本。
"""

from typing import Literal

import httpx
from pydantic import Field, NonNegativeInt, PositiveInt

from tests.m2.wire import Change, Public, read
from tests.m3.wire import route

REVIEWS = "reviews"
WAIVERS = "waivers"
EXPORTS = "exports"
ARCHIVES = "archives"
CHECKS = ("redlines", "placeholders", "consistency", "deferred", "diff")
KINDS = ("docx", "pdf")
REASON = "已确认接受此风险"
SHORT = "确认接受此风险"


class Count(Public):
    open: NonNegativeInt
    red: NonNegativeInt
    closed: NonNegativeInt


class Summary(Count):
    legacy: NonNegativeInt


class Check(Count):
    kind: str


class Waiver(Public):
    id: PositiveInt
    issue: str
    reason: str
    alias: str
    at: str


class Issue(Public):
    id: str = Field(min_length=1)
    kind: str
    rule: str
    title: str
    risk: Literal["green", "amber", "red"]
    state: Literal["open", "waived", "closed"]
    stage: int = Field(ge=1, le=6)
    section: str
    row: NonNegativeInt
    column: NonNegativeInt
    anchorId: str
    finding: str
    hint: str
    waiver: Waiver | None


class File(Public):
    format: Literal["docx", "pdf"]
    size: PositiveInt
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Page(Change):
    inputRevision: PositiveInt
    package: str
    states: list[str] = Field(min_length=6, max_length=6)
    status: Literal["empty", "processing", "ready", "exporting", "published", "stale"]
    proofId: str
    review: PositiveInt | None
    job: PositiveInt | None
    checks: list[Check]
    summary: Summary
    issues: list[Issue]
    brief: str = Field(max_length=1200)
    canExport: bool
    snapshot: PositiveInt | None
    formats: list[Literal["docx", "pdf"]]
    files: list[File]
    fallback: bool = False


class Decision(Change):
    review: PositiveInt
    decision: PositiveInt


class Archive(Change):
    mode: Literal["submitted", "abandoned"]
    snapshot: PositiveInt | None
    history: PositiveInt | None
    job: PositiveInt | None


def _check(group: str, rows: list[Issue]) -> Check:
    current = [i for i in rows if i.kind == group]
    active = [i for i in current if i.state == "open"]
    return Check(
        kind=group,
        open=len(active),
        red=sum(i.risk == "red" for i in active),
        closed=len(current) - len(active),
    )


def summary(item: Page) -> None:
    """对五类问题独立计数。红项是未处理项子集，遗留项包含已豁免记录。"""
    rows = item.issues
    assert len({row.id for row in rows}) == len(rows)
    for row in rows:
        assert row.kind in CHECKS and row.title and row.rule
        assert (row.state == "waived") == bool(row.waiver)
        assert (row.state == "closed") == (row.risk == "green")
        if row.waiver:
            assert row.waiver.issue == row.id and row.waiver.at and row.waiver.alias
    checks = [_check(kind, rows) for kind in CHECKS]
    assert checks == item.checks
    assert item.summary == Summary(
        open=sum(c.open for c in checks),
        red=sum(c.red for c in checks),
        closed=sum(c.closed for c in checks),
        legacy=sum(
            row.risk != "green" and row.kind in {"deferred", "placeholders"} for row in rows
        ),
    )
    assert item.brief.strip()
    required = [r for r in rows if r.state == "open" and (r.risk == "red" or r.kind == "deferred")]
    assert item.canExport == (item.status == "ready" and not required)


def view(client: httpx.Client, project: Change) -> Page:
    """回读项目版本与终审。未完成态不得漏出快照或可下载清单。"""
    path = route(project, REVIEWS)
    page = read(client.get(path, params={"revision": project.revision}), Page)
    assert (page.id, page.revision) == (project.id, project.revision)
    assert page.states[:5] == ["confirmed"] * 5 and page.proofId
    if page.status in {"ready", "exporting", "published"}:
        summary(page)
        assert page.review
    else:
        assert not page.issues and not page.canExport
    if page.status == "published":
        assert page.snapshot and page.formats and page.states[5] == "confirmed"
        assert page.revision in {page.inputRevision + 1, page.inputRevision + 2}
        assert [f.format for f in page.files] == page.formats
    else:
        assert not page.files and page.snapshot is None
        assert page.inputRevision == page.revision and page.states[5] != "confirmed"
    return page
