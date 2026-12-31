# 声明事务读写边界和可公开的数据形状。
# 领域层不持有数据库连接、会话凭证或框架响应。
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from apps.api.domain.workflow import Actor, States


@dataclass(frozen=True)
class Project:
    id: int
    title: str
    revision: int
    status: str
    stage: int
    deadline: datetime | None
    states: States
    risks: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class Job:
    id: int
    project: int | None
    revision: int
    kind: str
    status: str
    progress: int
    step: str
    expired: bool
    current: bool


@dataclass(frozen=True)
class Record:
    id: int
    at: datetime
    alias: str
    action: str
    target: str
    result: str
    model: str | None = None


@dataclass(frozen=True)
class Settings:
    revision: int
    offline: bool
    connected: bool = False
    selected_model: str | None = None


type Receipt = dict[str, int]


class Transaction(Protocol):
    @property
    def actor(self) -> Actor: ...
    def before(self, request: UUID, fingerprint: str) -> Receipt | None: ...
    def receipt(self, request: UUID, fingerprint: str, result: Receipt) -> None: ...
    def log(self, request: UUID, action: str, target: str, outcome: str) -> None: ...
    def records(self, outbound: bool, days: int) -> list[Record]: ...
    def settings(self, lock: bool = False) -> Settings: ...
    def save_mode(self, value: bool, revision: int) -> None: ...
    def projects(self, keyword: str, status: str) -> list[Project]: ...
    def project(self, identifier: int, lock: bool = False) -> Project: ...
    def new_project(self, title: str, deadline: datetime | None) -> int: ...
    def enqueue(self, project: int, revision: int, request: UUID, kind: str) -> int: ...
    def job(self, identifier: int, lock: bool = False) -> Job: ...
    def jobs(self) -> list[Job]: ...
    def transition(self, job: Job, status: str, step: str, progress: int) -> None: ...


class Database(Protocol):
    def begin(self, uid: UUID) -> AbstractContextManager[Transaction]: ...


@dataclass(frozen=True)
class Identity:
    uid: UUID
    seconds: int


class Authenticator(Protocol):
    def authenticate(self, account: str, password: str) -> Identity: ...
