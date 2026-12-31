# 阶段三和四的不可变快照、版本及本机技能端口。
# 只声明边界。数据库负责原子存储，技能无权写入或确认正文。
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.matches import Evidence, Matches
from apps.api.domain.workflow import States


@dataclass(frozen=True)
class Root:
    ref: str
    category: str


@dataclass(frozen=True)
class Score:
    ref: str
    category: str
    assets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Proposal:
    ref: str
    parent: str
    title: str
    scores: tuple[str, ...] = ()
    assets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Brief:
    category: str
    scores: tuple[str, ...] = ()
    assets: tuple[str, ...] = ()
    facts: tuple[str, ...] = ()
    history: tuple[str, ...] = ()


@dataclass(frozen=True)
class Issue:
    kind: str
    location: str


class Author(Protocol):
    def plan(self, roots: tuple[Root, ...], scores: tuple[Score, ...]) -> tuple[Proposal, ...]: ...
    def draft(self, brief: Brief) -> str: ...
    def scan(self, issues: tuple[Issue, ...]) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class Node:
    id: str
    parent: str
    title: str
    scores: tuple[str, ...] = ()
    assets: tuple[Evidence, ...] = ()
    anchor: str = ""
    mode: str = "text"
    mandatory: bool = False


@dataclass(frozen=True)
class Section:
    id: str
    version: int = 0
    human: str = ""
    draft: str = ""
    confirmed: bool = False
    history: tuple[Evidence, ...] = ()
    hints: tuple[str, ...] = ()
    fallback: bool = False


@dataclass(frozen=True)
class Snapshot:
    version: int
    text: str
    digest: str


@dataclass(frozen=True)
class Book:
    project: int
    revision: int
    package: str
    basis: str
    nodes: tuple[Node, ...] = ()
    sections: tuple[Section, ...] = ()
    task: str = ""
    target: str = ""
    job: int | None = None
    fallback: bool = False


@runtime_checkable
class Authoring(Matches, Protocol):
    def authoring(self, project: int, lock: bool = False) -> Book | None: ...
    def save_authoring(self, state: Book, states: States, request: UUID | None = None) -> Book: ...
    def section_versions(self, project: int, section: str) -> tuple[Snapshot, ...]: ...
    def renew_authoring_job(self, identifier: int, revision: int) -> None: ...
