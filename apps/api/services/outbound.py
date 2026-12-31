# 每个任务或问答独占一份授权快照。每次物理请求独立提交前账与终账。
# 闸口失败必须阻断；发送后只按已发事实结账，采用时另查权限。
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Self
from uuid import uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import ASK, Point, Skills
from apps.api.domain.online import INPUT_HINT as INPUT_HINT
from apps.api.domain.online import Online as Online
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Settings, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import scoped
from apps.api.services.jobs import publishable
from apps.api.services.settings import effective
from apps.api.services.skill_ledger import EXTRACT as EXTRACT
from apps.api.services.skill_ledger import NOTICE, Recovery
from apps.api.services.skill_ledger import AccountingError as AccountingError
from apps.api.services.skill_ledger import Ledger as Ledger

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


@dataclass(frozen=True)
class Run:
    scope: Scope
    online: Online | None
    mode: Settings | None
    model: str = ""
    private_names: tuple[str, ...] = field(default=(), repr=False)
    project_terms: tuple[str, ...] = field(default=(), repr=False)
    recovery: Recovery = field(default_factory=Recovery, compare=False, repr=False)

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

    def with_names(self, private_names: tuple[str, ...], project_terms: tuple[str, ...]) -> Self:
        """按本次筛查结果返回共享原领取和回退记录的副本，不修改原请求，不抛业务异常。"""
        return replace(self, private_names=private_names, project_terms=project_terms)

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
                tx.log(uuid4(), "模型建议未采用", f"任务/{s.job}", "转本机规则")

    @property
    def fallback_refs(self) -> set[str]:
        """已核实回退的原行号，仅在当前任务有效。"""
        return self.recovery.refs

    def recover(self, skill: str, part: int) -> None:
        """按原发起人复查领取和版本，审计成功后才标记本轮受影响项。"""
        self._verify(skill, fallback=True)
        self.recovery.parts.add((skill, part))

    def call[T](
        self,
        skill: str,
        part: int,
        remote: Callable[[Skills], T],
        local: Callable[[], T] | None = None,
        *,
        points: tuple[Point, ...] = (),
        refs: frozenset[str] = frozenset(),
        allow_rejected: bool = True,
    ) -> T:
        """按服务指定的用途调用，返回已结账并复核的建议。协议或记账失败禁止降级。"""
        if self.online is None:
            if local is None:
                raise BusinessError(Code.OFFLINE)
            return local()
        ledger = Ledger(self, skill, part, points, refs)
        try:
            value = remote(self.online.bind(ledger, model=self.model))
        except BusinessError as exc:
            _validate_error(ledger, exc)
            if exc.code == Code.BAD and ledger.status is None:
                raise UnsafeInput(Code.BAD) from None
            if (
                local is not None
                and skill not in {EXTRACT, ASK}
                and (allow_rejected or exc.code is not Code.BAD)
                and ledger.recoverable(exc.code)
            ):
                self.recover(skill, part)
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


def completed(step: str, run: Run | None) -> str:
    """仅为当前任务附加回退提示，成果视图另由其持久标记决定。"""
    return f"{step} {NOTICE}" if run and run.recovery.parts else step
