# 阶段二的不可变快照和适配端口。金额与比例使用十进制字符串。
# 不接收外部计算结果，不在此处处理数据库、模型或文件。
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.library import Hit, Vector
from apps.api.domain.tenders import Tenders
from apps.api.domain.workflow import States


@dataclass(frozen=True)
class Price:
    item_name: str
    qty: str
    unit_price_wan: str
    role: str = "item"


@dataclass(frozen=True)
class Parameter:
    key: str
    value: str


@dataclass(frozen=True)
class Offer:
    rows: tuple[Price, ...] = ()
    parameters: tuple[Parameter, ...] = ()
    omitted_wan: str = "0.00"
    rounding_accepted: bool = False


@dataclass(frozen=True)
class Material:
    id: int
    revision: int
    purpose: str
    signed_date: str = ""
    voltage_kv: str = ""
    scope: str = ""


@dataclass(frozen=True)
class Evidence:
    kind: str
    id: int
    revision: int
    page: int


@dataclass(frozen=True)
class Finding:
    id: str
    anchor_id: str
    group: str
    rule: str
    risk: str
    reason: str
    missing: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    candidates: tuple[Evidence, ...] = ()
    advice: str = ""
    fallback: bool = False


@dataclass(frozen=True)
class Decision:
    finding: str
    action: str
    reason: str
    source: Evidence | None = None


@dataclass(frozen=True)
class Matching:
    project: int
    revision: int
    rule_version: int
    package: str
    status: str
    basis: str
    offer: Offer = Offer()
    materials: tuple[Material, ...] = ()
    findings: tuple[Finding, ...] = ()
    decisions: tuple[Decision, ...] = ()
    job: int | None = None


@runtime_checkable
class Matches(Tenders, Protocol):
    def match_search(
        self, project: int, revision: int, kind: str, keyword: str, vector: Vector, limit: int
    ) -> list[Hit]: ...
    def matchable_projects(self) -> list[int]: ...
    def matching(self, project: int, lock: bool = False) -> Matching | None: ...
    def save_matching(
        self, state: Matching, states: States, request: UUID | None = None
    ) -> Matching: ...
    def renew_match_job(self, identifier: int, revision: int) -> None: ...


class Sheets(Protocol):
    def read(self, content: bytes, mime: str) -> tuple[tuple[str, ...], ...]: ...


class Advisor(Protocol):
    def advise(self, skill: str, rule: str, risk: str, missing: tuple[str, ...]) -> str: ...
