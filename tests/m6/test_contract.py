"""从工作台契约核对阶段五长任务及未登录门禁。
只发进程内请求，不使用本机数据库或文档服务。
"""

import re

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_workbench

ORIGIN = "http://127.0.0.1:8106"
BASE = "/api/projects/1/"
ACTIONS = (
    ("layouts", "post", "202"),
    ("layouts", "get", "200"),
    ("layout-suggestions/ignore", "post", "200"),
    ("layout-previews", "get", "200"),
    ("draft-exports", "post", "200"),
)


@pytest.mark.parametrize(("suffix", "method", "success"), ACTIONS)
def test_layout_requires_current_member(suffix: str, method: str, success: str) -> None:
    """核实排版接受异步请求，匿名请求在创建任务前被拒绝。"""
    app = create_workbench(origin=ORIGIN)
    paths = app.openapi()["paths"]
    [path] = [p for p in paths if re.sub(r"\{[^}]+\}", "1", p) == BASE + suffix]
    assert {success, "401", "403", "409", "422"} <= paths[path][method]["responses"].keys()
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.request(method, BASE + suffix)
        assert response.status_code == 401 and "no-store" in response.headers["cache-control"]
        problem = response.json()
        assert set(problem) == {"code", "message", "detail"}
        assert problem["code"] == "UNAUTHENTICATED" and problem["detail"] == {}
