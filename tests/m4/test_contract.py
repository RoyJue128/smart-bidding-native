"""用批准的阶段二路由和状态码核验工作台契约及匿名边界。
只走进程内正式工厂。集成栈另验真实组织、任务和持久化。
"""

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_workbench

ORIGIN = "http://127.0.0.1:8104"
PROJECT = "/api/projects/{identifier}/"
ROUTES = (
    ("matches", "get", "200"),
    ("match-recalculations", "post", "202"),
    ("price-imports", "post", "200"),
    ("price-trials", "post", "200"),
    ("prices", "put", "200"),
    ("decisions", "post", "200"),
    ("stages/{number}/confirmations", "post", "200"),
)


@pytest.mark.parametrize(("suffix", "method", "success"), ROUTES)
def test_matching_operations_require_a_current_member(
    suffix: str, method: str, success: str
) -> None:
    app = create_workbench(origin=ORIGIN)
    path = PROJECT + suffix
    paths = app.openapi()["paths"]
    assert path in paths, f"缺少阶段二接口 {path}"
    response_types = paths[path][method]["responses"].keys()
    assert {success, "401", "403", "409", "422"} <= response_types
    with TestClient(app, base_url=ORIGIN) as client:
        reply = client.request(method, path.format(identifier=1, number=2))
        assert reply.status_code == 401 and reply.json()["code"] == "UNAUTHENTICATED"
        assert set(reply.json()) == {"code", "message", "detail"} and not reply.json()["detail"]
        assert "no-store" in reply.headers["cache-control"]
