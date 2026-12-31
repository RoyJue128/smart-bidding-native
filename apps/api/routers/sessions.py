# 只提供内部登录及当前会话的查询、退出。
# 不开放注册、角色管理或任何上游令牌的读取。
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from apps.api.routers.context import Context
from apps.api.services.sessions import Session, Sessions

router = APIRouter()
COOKIE = "workbench_session"


class LoginForm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    password: SecretStr = Field(min_length=1, max_length=256)


class Member(BaseModel):
    id: UUID
    alias: str
    expiresAt: datetime


def _view(session: Session) -> Member:
    return Member(id=session.handle, alias=session.actor.alias, expiresAt=session.expires)


@router.post("/login")
def login(form: LoginForm, request: Request, response: Response) -> Member:
    """使用内部账号登录，返回非凭证会话摘要。认证失败或限流返回公开提示。"""
    sessions: Sessions = request.app.state.sessions
    key, session = sessions.login(
        form.account, form.password.get_secret_value(), request.cookies.get(COOKIE, "")
    )
    response.set_cookie(
        COOKIE, key, httponly=True, secure=request.url.scheme == "https", samesite="lax"
    )
    return _view(session)


@router.get("/api/sessions/current")
def current(ctx: Annotated[Context, Depends()]) -> Member:
    """读取已验证的当前会话摘要，失效时由统一入口拒绝。"""
    return _view(ctx.session)


@router.delete("/api/sessions/{handle}", status_code=204)
def logout(handle: UUID, request: Request, ctx: Annotated[Context, Depends()]) -> Response:
    """按非凭证会话代号退出并清除浏览器记录，对其他代号返回拒绝。"""
    ctx.sessions.logout(request.cookies.get(COOKIE, ""), handle)
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE, httponly=True, secure=request.url.scheme == "https", samesite="lax"
    )
    return response
