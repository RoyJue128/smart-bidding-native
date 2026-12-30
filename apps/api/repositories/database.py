# 一个业务请求一个数据库事务，关闭时一并清理角色与会话变量。
# 不解析请求体，不把底层驱动异常或地址交给接入层。
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from pydantic import ValidationError

from apps.api.domain.errors import BusinessError, Code
from apps.api.repositories.audit import Audit
from apps.api.repositories.reviews import ReviewStore


class Unit(ReviewStore, Audit):
    """组合本次操作可用的受限仓储。"""


class Postgres:
    def __init__(self, url: str) -> None:
        # 连接串只接受单个本机地址，拒绝查询参数另行指定数据库宿主。
        endpoint = urlsplit(url)
        self._url = (
            url
            if (
                endpoint.scheme in {"postgres", "postgresql"}
                and endpoint.hostname in {"127.0.0.1", "::1", "localhost"}
                and not endpoint.query
                and not endpoint.fragment
                and "," not in endpoint.netloc
            )
            else ""
        )

    @contextmanager
    def begin(self, uid: UUID) -> Iterator[Unit]:
        """输入已认证身份，返回事务上下文。角色无权时拒绝，数据库故障抛 OFFLINE。"""
        if not self._url:
            raise BusinessError(Code.OFFLINE)
        try:
            with psycopg.connect(self._url, connect_timeout=5) as conn:
                yield Unit(conn, uid)
        except psycopg.IntegrityError:
            raise BusinessError(Code.STALE) from None
        except psycopg.errors.InsufficientPrivilege:
            raise BusinessError(Code.DENIED) from None
        except (psycopg.Error, ValidationError):
            raise BusinessError(Code.OFFLINE) from None
