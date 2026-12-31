# 终审、个人豁免、正式快照及归档端口。私桶键不进入公开响应。
# 持久层保证组织、版本和领取的原子约束，文档和简报适配器只能返回候选结果。
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.layouts import Artifact, Extraction, Layouts
from apps.api.domain.workflow import States

SCAN = "review_scan"
EXPORT = "final_export"
TASKS = (SCAN, EXPORT)
KINDS = ("redlines", "placeholders", "consistency", "deferred", "diff")
FORMATS = ("docx", "pdf")
RISK_TITLE = "未闭环风险自查提示页"


@dataclass(frozen=True)
class CheckSummary:
    kind: str
    open: int
    red: int
    closed: int


class Reviewer(Protocol):
    def brief(self, checks: tuple[CheckSummary, ...]) -> str: ...


@dataclass(frozen=True)
class Issue:
    id: str
    kind: str
    rule: str
    title: str
    risk: str
    stage: int
    section: str = ""
    row: int = 0
    column: int = 0
    anchor_id: str = ""
    finding: str = ""
    hint: str = ""


@dataclass(frozen=True)
class Waiver:
    id: int
    issue: str
    reason: str
    alias: str
    at: str


@dataclass(frozen=True)
class Notice:
    issue: str
    title: str
    reason: str
    alias: str
    at: str


@dataclass(frozen=True)
class FinalFiles:
    docx: bytes
    pdf: bytes


class Finalizer(Protocol):
    def finalize(self, docx: bytes, notices: tuple[Notice, ...]) -> FinalFiles: ...
    def inspect(self, docx: bytes, pdf: bytes, notices: tuple[Notice, ...]) -> Extraction: ...


@dataclass(frozen=True)
class Publication:
    format: str
    artifact: Artifact


@dataclass(frozen=True)
class Report:
    project: int
    revision: int
    package: str
    proof: str
    basis: str
    status: str = "processing"
    review: int | None = None
    issues: tuple[Issue, ...] = ()
    brief: str = ""
    waivers: tuple[Waiver, ...] = ()
    formats: tuple[str, ...] = ()
    job: int | None = None
    snapshot: int | None = None
    files: tuple[Publication, ...] = ()
    fallback: bool = False


@dataclass(frozen=True)
class Archive:
    project: int
    revision: int
    mode: str
    snapshot: int | None = None
    history: int | None = None
    job: int | None = None


@runtime_checkable
class Reviews(Layouts, Protocol):
    def review(self, project: int, lock: bool = False) -> Report | None: ...
    def save_review(self, state: Report, states: States, request: UUID | None = None) -> Report: ...
    def waive(
        self, project: int, revision: int, review: int, issue: str, reason: str, request: UUID
    ) -> Waiver: ...
    def renew_review_job(self, identifier: int, revision: int) -> None: ...
    def legacy_entities(self, project: int) -> tuple[str, ...]: ...
    def archive_project(
        self,
        project: int,
        revision: int,
        mode: str,
        snapshot: int | None,
        copy: Publication | None,
        request: UUID,
    ) -> Archive: ...
