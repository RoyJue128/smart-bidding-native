# 只允许同一授权快照中的连续物理批次。每次外发前后独立提交，失败后不可重发。
# 回退需要已提交的真实终账。只传行引用，绝不改写原状态或记录正文、名称。
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import Outcome, Point
from apps.api.domain.operations import Outbound
from apps.api.domain.records import Database, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import scoped

EXTRACT = "tender-clause-extract"
NOTICE = "部分批次已由本机规则兜底，请重点核对"


class AccountingError(BusinessError):
    """台账或发送协议失败，绝不采用结果或自动重发。"""


@dataclass
class Recovery:
    """仅在本次领取内共享。按技能、分项和本次文档原行定位已核实的回退。"""

    parts: set[tuple[str, int]] = field(default_factory=set)
    refs: set[str] = field(default_factory=set)

    def used(self, part: int) -> bool:
        """按当前结果项取标记。同一章撰写与扫描独立计入，成功调用不会消除另一项回退。"""
        return any(number == part for _, number in self.parts)


class _LedgerScope(Protocol):
    """台账只读本次授权的归属和定位，复核仍由原任务执行。"""

    @property
    def db(self) -> Database: ...
    @property
    def actor(self) -> Actor: ...
    @property
    def project(self) -> int: ...
    @property
    def revision(self) -> int: ...
    @property
    def stage(self) -> int: ...
    @property
    def job(self) -> int: ...
    @property
    def lease(self) -> int: ...
    @property
    def document(self) -> int: ...
    def check(self, tx: Transaction, skill: str) -> None: ...


class _LedgerRun(Protocol):
    """只提供记账、复核和回退所需能力，台账不依赖外发编排器。"""

    @property
    def scope(self) -> _LedgerScope: ...
    @property
    def model(self) -> str: ...
    @property
    def private_names(self) -> tuple[str, ...]: ...
    @property
    def project_terms(self) -> tuple[str, ...]: ...
    @property
    def recovery(self) -> Recovery: ...
    def check_mode(self, tx: Transaction) -> None: ...
    def recover(self, skill: str, part: int) -> None: ...


def _record(
    tx: Transaction, request: UUID, project: int, skill: str, segment: str, status: str, model: str
) -> None:
    if not isinstance(tx, Outbound):
        raise AccountingError(Code.OFFLINE)
    tx.outbound(request, project, skill, segment, status, model)


class Ledger:
    """只允许本次技能按序分批。不完整或错序回调使整个结果失效。"""

    def __init__(
        self,
        run: _LedgerRun,
        skill: str,
        part: int,
        points: tuple[Point, ...] = (),
        refs: frozenset[str] = frozenset(),
    ) -> None:
        self.points = points
        self.refs = refs
        self.closed: UUID | None = None
        self.recovered = False
        self.run = run
        self.skill = skill
        self.part = part
        self.batch = 0
        self.pending: UUID | None = None
        self.status: Outcome | None = None
        self.blocked = False

    @property
    def private_names(self) -> tuple[str, ...]:
        """仅向本机脱敏钩子提供禁发词，不参与台账或出站数据组装。"""
        return self.run.private_names

    @property
    def project_terms(self) -> tuple[str, ...]:
        """本机项目标题与编号。与客户、联系人重合时仍按私名拦截。"""
        return self.run.project_terms

    @property
    def public_titles(self) -> tuple[str, ...]:
        """未获得独立的公开授权。文档不能自行授予权限。"""
        return ()

    @property
    def public_companies(self) -> tuple[str, ...]:
        """没有经独立认证的非客户企业授权。"""
        return ()

    def _segment(self, batch: int) -> str:
        s = self.run.scope
        return f"v{s.revision}:s{s.stage}:j{s.job}:l{s.lease}:d{s.document}:p{self.part}:b{batch}"

    def before(self, skill: str, batch: int = 1) -> UUID:
        """每批出站前提交占位，返回独立请求号。任何异常均禁止发送。"""
        self._guard()
        self.blocked = True
        if (
            skill != self.skill
            or type(batch) is not int
            or batch != self.batch + 1
            or (batch > 1 and skill != EXTRACT)
            or type(self.part) is not int
            or self.part < 1
        ):
            raise AccountingError(Code.DENIED)
        s = self.run.scope
        request = uuid4()
        with scoped(s.db, s.actor) as tx:
            self.run.check_mode(tx)
            s.check(tx, skill)
            _record(tx, request, s.project, skill, self._segment(batch), "started", self.run.model)
        self.recovered = False
        self.status = None
        self.closed = None
        self.pending = request
        self.batch = batch
        self.blocked = False
        return request

    def finish(self, request: UUID, status: Outcome) -> None:
        """只追加对应请求的真实结果。提交失败禁止采用，保留未闭账熔断。"""
        if self.blocked or self.pending is None or request != self.pending:
            self.blocked = True
            raise AccountingError(Code.OFFLINE)
        self.blocked = True
        if status not in ("succeeded", "failed", "timeout", "rejected"):
            raise AccountingError(Code.OFFLINE)
        s = self.run.scope
        with scoped(s.db, s.actor) as tx:
            _record(
                tx,
                request,
                s.project,
                self.skill,
                self._segment(self.batch),
                status,
                self.run.model,
            )
        self.pending = None
        self.status = status
        self.closed = request
        self.blocked = False

    def _guard(self) -> None:
        if (
            self.blocked
            or self.pending is not None
            or (not self.recovered and self.status not in (None, "succeeded"))
        ):
            self.blocked = True
            raise AccountingError(Code.OFFLINE)

    def accept(self, result: object) -> None:
        """检查账目完整性。无提取线索时只可返回空元组，不制造外发。"""
        self._guard()
        if self.batch == 0 and not (self.skill == EXTRACT and result == ()):
            raise AccountingError(Code.OFFLINE)

    def recoverable(self, code: Code) -> bool:
        """只有本轮已完成终账、未被消费且与故障码精确配对的回执可回退。"""
        return (
            not self.blocked
            and self.pending is None
            and self.closed is not None
            and not self.recovered
            and (
                (self.status == "rejected" and code is Code.BAD)
                or (self.status == "timeout" and code is Code.OFFLINE)
                or (self.status == "failed" and code is Code.BUSY)
            )
        )

    def fallback(self, request: UUID, batch: int, refs: tuple[str, ...], code: Code) -> None:
        """只接受刚刚闭账的本章失败批。越界、重复、授权或记账失败均阻断后续调用。"""
        eligible = self.recoverable(code)
        self.blocked = True
        if (
            not eligible
            or self.skill != EXTRACT
            or request != self.closed
            or type(batch) is not int
            or batch != self.batch
            or type(refs) is not tuple
            or not 1 <= len(refs) <= 40
            or any(type(ref) is not str or ref not in self.refs for ref in refs)
            or len(set(refs)) != len(refs)
            or not self.run.recovery.refs.isdisjoint(refs)
        ):
            raise AccountingError(Code.OFFLINE)
        self.run.recover(self.skill, self.part)
        self.run.recovery.refs.update(refs)
        self.recovered = True
        self.blocked = False
