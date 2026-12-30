# 声明资料、历史库、规则与离线处理端口。只包含内部已验证的数据。
# 对外响应单独映射，绝不透出对象键、向量或文件号。
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.records import Transaction
from apps.api.domain.workflow import Actor

type Vector = tuple[float, ...]


@dataclass(frozen=True)
class FieldValue:
    name: str
    value: str
    confidence: str
    page: int


@dataclass(frozen=True)
class Block:
    chapter: str
    text: str
    page: int


@dataclass(frozen=True)
class Parsed:
    pages: tuple[str, ...]
    fields: tuple[FieldValue, ...] = ()


@dataclass(frozen=True)
class Entry:
    kind: str
    title: str
    mime: str
    id: int = 0
    revision: int = 1
    file_id: int = 0
    file_revision: int = 1
    job: int | None = None
    status: str = "processing"
    pages: int = 0
    category: str = ""
    fields: tuple[FieldValue, ...] = ()
    source: str = "local_upload"
    outcome: str = "submitted"
    bid_code: str = ""
    submitted_at: str | None = None
    project: int | None = None
    blocks: tuple[Block, ...] = ()
    sanitized: bool = False


@dataclass(frozen=True)
class Rules:
    revision: int = 0
    cert_warn_days: int = 60
    star_symbols: tuple[str, ...] = ("*", "★", "▲")
    limit_warn_pct: str = "95"
    required_contract_pages: tuple[str, ...] = ("stamp", "date", "scope")


@dataclass(frozen=True)
class Hit:
    kind: str
    id: int
    revision: int
    index: int


@runtime_checkable
class Library(Transaction, Protocol):
    def entries(self, kind: str) -> list[Entry]: ...
    def entry(self, kind: str, identifier: int, lock: bool = False) -> Entry: ...
    def save_entry(self, item: Entry, key: str | None = None) -> Entry: ...
    def remove_entry(self, item: Entry) -> None: ...
    def library_job(self, item: Entry, request: UUID, kind: str) -> int: ...
    def job_entry(self, identifier: int, lock: bool = False) -> Entry: ...
    def renew_library_job(self, identifier: int, revision: int) -> None:
        """按任务和领取版本续租，不变更版本。过期、撤销或输入失效时抛业务异常。"""
        ...

    def rules(self, lock: bool = False) -> Rules: ...
    def save_rules(self, rules: Rules) -> None: ...
    def unindex(self, kind: str, identifier: int) -> None: ...
    def index_entry(self, item: Entry, vectors: tuple[Vector, ...]) -> None: ...
    def search(self, kind: str, keyword: str, vector: Vector, limit: int) -> list[Hit]: ...


class Storage(Protocol):
    def read(self, actor: Actor, org: int, key: str) -> bytes: ...
    def put(self, actor: Actor, key: str, content: bytes, mime: str) -> None: ...
    def discard(self, actor: Actor, key: str) -> None: ...


class Documents(Protocol):
    def parse(self, content: bytes, mime: str, category: str) -> Parsed: ...
    def preview(self, content: bytes, mime: str, page: int, alias: str) -> bytes: ...


class Embedder(Protocol):
    def embed(self, text: str) -> Vector: ...
