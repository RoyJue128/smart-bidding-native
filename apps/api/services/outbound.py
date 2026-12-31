# 每个任务或问答独占一份授权快照。每次物理请求独立提交前账与终账。
# 闸口失败不能按模型限流或超时降级；发送后只按已发事实结账，采用时另查权限。
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import ASK, Outcome, Point, Skills
from apps.api.domain.online import INPUT_HINT as INPUT_HINT
from apps.api.domain.online import Online as Online
from apps.api.domain.operations import Outbound, owner
from apps.api.domain.records import Database, Settings, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import scoped
from apps.api.services.jobs import publishable
from apps.api.services.settings import effective

EXTRACT = "tender-clause-extract"
SCAN = "consistency-and-placeholder-scan"
_ALLOWED = {
    "tender_package": (1, (EXTRACT,)),
    "tender_addendum": (1, (EXTRACT,)),
    "match_recalculate": (2, ("gap-remediation-advisor", "deviation-table-draft")),
    "outline_plan": (3, ("outline-planner",)),
    "chapter_draft": (4, ("section-draft-writer", SCAN)),
    "review_scan": (6, (SCAN, "supervisor-review-brief")),
}


class ModelError(BusinessError):
    """仅用于模型本身的拒绝、限流或不可用，不携带外部错误。"""


class UnsafeInput(ModelError):
    """在脱敏或语义提炼阶段拒绝，未创建该次出站事件。"""


class SettingsChanged(BusinessError):
    """处理期间组织引擎设置已变化，不得沿用本轮建议。"""


class AccountingError(BusinessError):
    """台账或发送协议失败，绝不采用结果或自动重发。"""


SETTING_HINT = "AI 设置已更新，请刷新后按新设置重试。"


def failure_message(error: Exception) -> str:
    """对受控调用故障返回固定中文说明，其余业务沿用各任务的原有提示。"""
    if isinstance(error, SettingsChanged):
        return SETTING_HINT
    if isinstance(error, AccountingError):
        return "外发记录或授权未能确认，请核对任务状态与台账后重试。"
    if isinstance(error, UnsafeInput):
        return INPUT_HINT
    if isinstance(error, ModelError):
        if error.code == Code.BAD:
            return "模型回复未通过安全校验，请核对依据后重试。"
        return "模型暂不可用，请稍后重试或联系管理员核对服务配置。"
    return ""


@dataclass(frozen=True)
class Scope:
    db: Database
    actor: Actor
    project: int
    revision: int
    stage: int
    verify: Callable[[Transaction], object]
    job: int = 0
    lease: int = 0
    document: int = 0

    def check(self, tx: Transaction, skill: str) -> None:
        """核对任务用途、原发起人、领取版本和业务快照。无授权抛业务异常。"""
        if self.job:
            job = tx.job(self.job, True)
            stage, skills = _ALLOWED.get(job.kind, (0, ()))
            if (
                job.id != self.job
                or job.project != self.project
                or owner(tx, self.job) != self.actor
            ):
                raise BusinessError(Code.DENIED)
            if self.stage != stage or skill not in skills or (stage == 1) != (self.document > 0):
                raise BusinessError(Code.DENIED)
            if not publishable(job, self.lease):
                raise BusinessError(Code.JOB)
        elif skill != ASK or self.lease or self.document:
            raise BusinessError(Code.DENIED)
        self.verify(tx)


def _record(
    tx: Transaction, request: UUID, project: int, skill: str, segment: str, status: str, model: str
) -> None:
    if not isinstance(tx, Outbound):
        raise AccountingError(Code.OFFLINE)
    tx.outbound(request, project, skill, segment, status, model)


class Ledger:
    """只允许本次技能按序分批。不完整或错序回调使整个结果失效。"""

    def __init__(self, run: "Run", skill: str, part: int, points: tuple[Point, ...] = ()) -> None:
        self.points = points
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
        self.blocked = False

    def _guard(self) -> None:
        if self.blocked or self.pending is not None or self.status not in (None, "succeeded"):
            self.blocked = True
            raise AccountingError(Code.OFFLINE)

    def accept(self, result: object) -> None:
        """检查账目完整性。无提取线索时只可返回空元组，不制造外发。"""
        self._guard()
        if self.batch == 0 and not (self.skill == EXTRACT and result == ()):
            raise AccountingError(Code.OFFLINE)


@dataclass(frozen=True)
class Run:
    scope: Scope
    online: Online | None
    mode: Settings | None
    model: str = ""
    private_names: tuple[str, ...] = field(default=(), repr=False)

    @classmethod
    def start(cls, scope: Scope, online: Online | None) -> "Run":
        """在技能调用前读取本组织模式。无在线配置时沿用纯本机入口。"""
        if online is None:
            return cls(scope, None, None)
        with scoped(scope.db, scope.actor) as tx:
            setting = tx.settings()
        return cls(
            scope, None if setting.offline else online, setting, effective(setting, online.model)
        )

    def check_mode(self, tx: Transaction) -> None:
        """在发起或发布事务首先锁定组织设置，切换过模式即拒绝旧任务结果。"""
        if self.mode is not None and tx.settings(lock=True) != self.mode:
            raise SettingsChanged(Code.STALE)

    def _verify(self, skill: str, *, fallback: bool = False) -> None:
        s = self.scope
        with scoped(s.db, s.actor) as tx:
            self.check_mode(tx)
            s.check(tx, skill)
            if fallback:
                tx.log(uuid4(), "模型限流或超时", f"任务/{s.job}", "转本机规则")

    def call[T](
        self,
        skill: str,
        part: int,
        remote: Callable[[Skills], T],
        local: Callable[[], T] | None = None,
        *,
        points: tuple[Point, ...] = (),
    ) -> T:
        """按服务指定的用途调用，返回已结账并复核的建议。协议或记账失败禁止降级。"""
        if self.online is None:
            if local is None:
                raise BusinessError(Code.OFFLINE)
            return local()
        ledger = Ledger(self, skill, part, points)
        try:
            value = remote(self.online.bind(ledger, model=self.model))
        except BusinessError as exc:
            _validate_error(ledger, exc)
            if exc.code == Code.BAD and ledger.status is None:
                raise UnsafeInput(Code.BAD) from None
            if local is not None and _temporary(ledger, exc):
                self._verify(skill, fallback=True)
                return local()
            raise ModelError(exc.code) from None
        except Exception:
            raise BusinessError(Code.OFFLINE) from None
        ledger.accept(value)
        self._verify(skill)
        return value


def _validate_error(ledger: Ledger, error: BusinessError) -> None:
    if isinstance(error, SettingsChanged):
        raise error
    if ledger.blocked or ledger.pending is not None:
        if error.code in {Code.STAGE, Code.SESSION, Code.STALE, Code.DENIED, Code.JOB, Code.BUSY}:
            raise AccountingError(error.code) from None
        raise AccountingError(Code.OFFLINE) from None
    if error.code not in {Code.BUSY, Code.BAD, Code.OFFLINE}:
        raise error


def _temporary(ledger: Ledger, error: BusinessError) -> bool:
    return (ledger.status == "timeout" and error.code == Code.OFFLINE) or (
        ledger.status == "failed" and error.code == Code.BUSY
    )
