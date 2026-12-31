# 将内部账号登录交给部署方指定的 Supabase Auth 实例。
# 不保存密码和上游令牌，禁止自动重定向、代理或输出响应体。
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, ValidationError

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Identity

TIMEOUT_SECONDS = 5


class _User(BaseModel):
    id: UUID


class _Grant(BaseModel):
    user: _User
    expires_in: int = Field(strict=True, gt=0)


def _check_endpoint(address: str) -> None:
    try:
        url = urlsplit(address)
        valid = (
            url.hostname in {"localhost", "127.0.0.1", "::1"}
            and url.scheme in {"http", "https"}
            and url.username is None
            and url.path in {"", "/auth/v1"}
            and not url.query
            and not url.fragment
            and url.port != 0
        )
    except ValueError:
        raise BusinessError(Code.OFFLINE) from None
    if not valid:
        raise BusinessError(Code.OFFLINE)


class SupabaseAuth:
    def __init__(self, endpoint: str, anon: str = "") -> None:
        self._url = endpoint.rstrip("/")
        self._headers = {"apikey": anon} if anon else {}

    def authenticate(self, account: str, password: str) -> Identity:
        """用内部账号与密码校验身份，仅返回代号及有效期。失败抛 LOGIN 或 OFFLINE。"""
        _check_endpoint(self._url)
        try:
            result = httpx.post(
                self._url + "/token?grant_type=password",
                json={"email": account, "password": password},
                headers=self._headers,
                timeout=TIMEOUT_SECONDS,
                trust_env=False,
                follow_redirects=False,
            )
            if result.status_code in {400, 401, 403, 422}:
                raise BusinessError(Code.LOGIN)
            if result.status_code == 429:
                raise BusinessError(Code.BUSY)
            result.raise_for_status()
            grant = _Grant.model_validate_json(result.content)
            return Identity(grant.user.id, grant.expires_in)
        except (httpx.HTTPError, ValidationError):
            raise BusinessError(Code.OFFLINE) from None
