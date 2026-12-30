"""核对阶段三、四的公开写入契约和未登录响应。
使用进程内工作台，不触发解析、技能、存储或真实网络。
"""

import re

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_workbench

ORIGIN = "http://127.0.0.1:8105"
BASE = "/api/projects/1/"
ROUTES = (
    ("outlines/1", "get", "200"),
    ("outlines/1", "put", "200"),
    ("outline-plans", "post", "202"),
    ("sections", "get", "200"),
    ("sections/1", "put", "200"),
    ("sections/1/drafts", "post", "202"),
    ("sections/1/versions", "get", "200"),
    ("sections/1/restorations", "post", "200"),
    ("sections/1/confirmations", "post", "200"),
)


@pytest.mark.parametrize(("suffix", "method", "success"), ROUTES)
def test_authoring_requires_login(suffix: str, method: str, success: str) -> None:
    app = create_workbench(origin=ORIGIN)
    paths = app.openapi()["paths"]
    routes = [p for p in paths if re.sub(r"\{[^}]+\}", "1", p) == BASE + suffix]
    assert len(routes) == 1, "缺少大纲、正文或回滚接口"
    operation = paths[routes[0]][method]
    assert {success, "401", "403", "409", "422"} <= operation["responses"].keys()
    path = re.sub(r"\{[^}]+\}", "1", routes[0])
    with TestClient(app, base_url=ORIGIN) as client:
        reply = client.request(method, path)
        assert reply.status_code == 401 and reply.json()["code"] == "UNAUTHENTICATED"
        assert set(reply.json()) == {"code", "message", "detail"} and not reply.json()["detail"]
        assert "no-store" in reply.headers["cache-control"]
