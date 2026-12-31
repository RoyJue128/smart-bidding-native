# 招标文件专用的锚点、候选、可追溯快照和事务端口。
# 内部记录不可直接响应；文件号、指纹和适配参数仅在服务内使用。
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.records import Receipt, Transaction
from apps.api.domain.workflow import States


@dataclass(frozen=True)
class Package:
    ref: str
    name: str


@dataclass(frozen=True)
class Line:
    ref: str
    text: str
    chapter: str
    number: str
    page: int | None
    bbox: tuple[float, float, float, float] | None
    package: str = ""
    confidence: str | None = None
    is_table: bool = False
    template: str = ""
    fields: tuple[str, ...] = ()
    target: str = ""
    action: str = ""
    node: str = ""
    uncertain: bool = False


@dataclass(frozen=True)
class Split:
    pages: int
    packages: tuple[Package, ...]
    lines: tuple[Line, ...]


@dataclass(frozen=True)
class Document:
    id: int
    file_id: int
    file_revision: int
    kind: str
    mime: str
    digest: str
    pages: int = 0


@dataclass(frozen=True)
class Candidate:
    ref: str
    table: str
    section: str
    confidence: str | None


@dataclass(frozen=True)
class Clause:
    id: str
    document: int
    line: Line
    table: str
    section: str
    confidence: str | None
    risk: str
    critical: bool
    star: bool
    source: str
    text: str
    confirmed: bool = False
    isolated: bool = False
    fallback: bool = False


@dataclass(frozen=True)
class Delta:
    action: str
    before: Clause | None
    after: Clause | None


@dataclass(frozen=True)
class Tender:
    project: int
    revision: int
    status: str
    documents: tuple[Document, ...]
    job: int | None = None
    packages: tuple[Package, ...] = ()
    package: str = ""
    clauses: tuple[Clause, ...] = ()
    changes: tuple[Delta, ...] = ()
    tender_code: str = ""
    max_bid_limit_wan: str | None = None


class Splitter(Protocol):
    def split(self, content: bytes, mime: str) -> Split: ...


class Extractor(Protocol):
    def extract(self, lines: tuple[Line, ...]) -> tuple[Candidate, ...]: ...


@runtime_checkable
class Tenders(Transaction, Protocol):
    def tender(self, project: int, lock: bool = False) -> Tender | None: ...
    def attach_tender(
        self, project: int, kind: str, mime: str, digest: str, key: str
    ) -> Document: ...
    def tender_receipt(self, project: int, digest: str) -> Receipt | None: ...
    def save_tender(
        self, state: Tender, states: States, request: UUID | None = None, kind: str = ""
    ) -> Tender: ...
    def renew_tender_job(self, identifier: int, revision: int) -> None: ...
    def record_review(
        self, project: int, revision: int, request: UUID, clause: str, action: str
    ) -> None: ...
