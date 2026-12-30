"""用架构中的业务入口验证 M3 已接入真实工厂，匿名请求须在定位资源前拒绝。
不启动服务或读取实际身份，不以生成的接口文件推断应有路径。
"""

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_workbench

ORIGIN = "http://127.0.0.1:8103"
PROJECT = "/api/projects/{identifier}/"
ROUTES = (
    ("tender-documents", "post", "202"),
    ("addendum-resolutions", "post", "200"),
    ("packages", "post", "202"),
    ("addenda", "post", "202"),
    ("tables", "get", "200"),
    ("previews", "get", "200"),
    ("clause-confirmations", "post", "200"),
)


@pytest.mark.parametrize(("suffix", "method", "success"), ROUTES)
def test_stage_one_requires_an_authorized_member(suffix: str, method: str, success: str) -> None:
    app = create_workbench(origin=ORIGIN)
    route = PROJECT + suffix
    paths = app.openapi()["paths"]
    assert route in paths, f"缺少阶段一接口 {route}"
    operation = paths[route][method]
    assert {success, "401", "403"} <= operation["responses"].keys()
    with TestClient(app, base_url=ORIGIN) as client:
        response = client.request(method, route.format(identifier=1))
        assert response.status_code == 401
        assert response.json()["code"] == "UNAUTHENTICATED"
        assert "no-store" in response.headers["cache-control"]
