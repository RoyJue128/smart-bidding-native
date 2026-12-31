# 组织偏好和两类只读台账，限制时间范围和输入字段。
# 不允许提交模型凭据或直接写入审计台账。
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, StrictBool

from apps.api.routers.context import Context, Write
from apps.api.services import access, rules, settings

router = APIRouter(prefix="/api/settings")
Ctx = Annotated[Context, Depends()]


class Mode(Write):
    offline: StrictBool


class Engine(Write):
    model: settings.Model


class Settings(BaseModel):
    revision: int
    offline: bool
    connected: bool = False


@router.get("/ai-model")
def selected(ctx: Ctx) -> settings.ModelChoice:
    """读取组织生效型号及来源。未选择时沿用服务端默认值，无需配置密钥。"""
    return settings.choice(ctx.db, ctx.actor, ctx.default_model)


@router.put("/ai-model")
def select(form: Engine, ctx: Ctx) -> access.Receipt:
    """以最新设置版本选择组织型号，仅影响之后的请求，不改变离线偏好。"""
    return settings.select(ctx.db, ctx.actor, form.requestId, form.revision, form.model)


@router.get("/offline-modes")
def mode(ctx: Ctx) -> Settings:
    """读取离线设置与受控连接状态，身份失效时拒绝。"""
    state = access.mode(ctx.db, ctx.actor, ctx.online is not None)
    return Settings(revision=state.revision, offline=state.offline, connected=state.connected)


@router.put("/offline-modes")
def update(ctx: Ctx, form: Mode) -> access.Receipt:
    """输入离线偏好并返回新版本，过期时拒绝。"""
    return settings.save(ctx.db, ctx.actor, form.requestId, form.revision, form.offline)


@router.get("/records")
def records(
    ctx: Ctx,
    kind: Literal["audit", "outbound"] = "audit",
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> list[access.Record]:
    """按类别和天数返回台账摘要，非法类型或越界天数拒绝。"""
    return access.records(ctx.db, ctx.actor, kind == "outbound", days)


class RuleView(BaseModel):
    revision: int
    certWarnDays: int
    starSymbols: tuple[str, ...]
    limitWarnPct: str
    requiredContractPages: tuple[str, ...]


class RuleUpdate(Write):
    certWarnDays: int = Field(strict=True, ge=1, le=730)
    starSymbols: tuple[Literal["*", "★", "▲"], ...] = Field(min_length=1, max_length=3)
    limitWarnPct: str = Field(max_length=6)
    requiredContractPages: tuple[Literal["stamp", "date", "scope"], ...] = Field(
        min_length=1, max_length=3
    )


@router.get("/rules")
def current_rules(ctx: Ctx) -> RuleView:
    """返回本组织已生效的四类规则，成员失效或规则读取异常拒绝。"""
    item = rules.current(ctx.db, ctx.actor)
    return RuleView(
        revision=item.revision,
        certWarnDays=item.cert_warn_days,
        starSymbols=item.star_symbols,
        limitWarnPct=item.limit_warn_pct,
        requiredContractPages=item.required_contract_pages,
    )


@router.put("/rules")
def update_rules(ctx: Ctx, form: RuleUpdate) -> access.Receipt:
    """输入规则参数和预期版本，返回新版本。越界、重复选项或旧版拒绝。"""
    item = rules.Rules(
        form.revision,
        form.certWarnDays,
        form.starSymbols,
        form.limitWarnPct,
        form.requiredContractPages,
    )
    return rules.save(ctx.db, ctx.actor, form.requestId, item)
