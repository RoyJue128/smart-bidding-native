"""为工作台 HTTP 边界测试提供进程内会话和事务观察点。
替换认证和事务端口，保留正式路由、会话、权限及业务编排。
"""

from collections.abc import Iterator
from contextlib import contextmanager
from secrets import token_urlsafe
from unittest.mock import MagicMock
from uuid import UUID

import httpx
from fastapi.testclient import TestClient

from apps.api.domain.records import Authenticator, Database, Identity, Transaction
from apps.api.domain.workflow import Actor
from apps.api.main import create_workbench
from apps.api.services.sessions import Sessions

ORIGIN = "http://127.0.0.1:8123"
ACTOR = Actor(UUID(int=17), 1, "成员甲")


def login(client: TestClient) -> httpx.Response:
    """用一次性合成输入走登录入口，返回真实路由响应。"""
    response: httpx.Response = client.post(
        "/login", json={"account": "member@example.com", "password": token_urlsafe()}
    )
    return response


@contextmanager
def workbench() -> Iterator[tuple[TestClient, MagicMock, MagicMock]]:
    """返回工作台、事务与认证端口，退出时关闭测试客户端。"""
    tx = MagicMock(spec_set=Transaction)
    tx.actor = ACTOR
    tx.before.return_value = None
    db = MagicMock(spec_set=Database)
    db.begin.return_value.__enter__.return_value = tx
    auth = MagicMock(spec_set=Authenticator)
    auth.authenticate.return_value = Identity(ACTOR.uid, 600)
    app = create_workbench(origin=ORIGIN)
    app.state.database = db
    app.state.sessions = Sessions(db, auth)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        yield client, tx, auth
