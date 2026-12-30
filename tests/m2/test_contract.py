"""在工作台真实装配入口核对 M2 的方法、受保护路径和长任务回执。
只使用公开路由，不创建账号，不启动数据库或浏览器。
"""

import re

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_workbench

ORIGIN = "http://127.0.0.1:8102"
ASSETS = "/api/knowledge-assets"
HISTORY = "/api/history-bids"
RULES = "/api/settings/rules"
RESOURCES = (ASSETS, HISTORY)


@pytest.mark.parametrize("path", RESOURCES)
def test_library_methods_and_upload_limits(path: str) -> None:
    paths = create_workbench().openapi()["paths"]
    assert path in paths, f"缺少资料库入口 {path}"
    assert {"get", "post"} <= paths[path].keys()
    assert {"202", "413", "415"} <= paths[path]["post"]["responses"].keys()
    detail = [key for key in paths if re.fullmatch(path + r"/\{\w+\}", key)]
    assert len(detail) == 1
    assert {"get", "patch", "delete"} <= paths[detail[0]].keys()


def test_versioned_rule_settings() -> None:
    paths = create_workbench().openapi()["paths"]
    assert RULES in paths, "缺少规则设置入口"
    assert {"get", "put"} <= paths[RULES].keys()
    assert {"409", "422"} <= paths[RULES]["put"]["responses"].keys()


def test_login_precedes_resource_lookup_and_validation() -> None:
    with TestClient(create_workbench(origin=ORIGIN), base_url=ORIGIN) as client:
        for path in (*RESOURCES, RULES, ASSETS + "/1", HISTORY + "/1"):
            response = client.get(path)
            assert response.status_code == 401
            assert response.json()["code"] == "UNAUTHENTICATED"
            assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize("path", RESOURCES)
def test_preview_binding_and_long_task_receipts(path: str) -> None:
    routes = create_workbench().openapi()["paths"]
    detail = routes[path + "/{identifier}"]
    assert {"202", "409", "422"} <= detail["patch"]["responses"].keys()
    assert {"200", "409", "422"} <= detail["delete"]["responses"].keys()
    page = routes[path + "/{identifier}/previews"]["get"]
    assert {"200", "401", "403", "409", "422"} <= page["responses"].keys()
    assert {p["name"] for p in page["parameters"]} == {"identifier", "revision", "page"}
    assert all(p["required"] for p in page["parameters"])


def test_search_exposes_only_public_filters() -> None:
    operation = create_workbench().openapi()["paths"]["/api/retrievals"]["get"]
    assert {p["name"] for p in operation["parameters"]} == {"keyword", "kind", "limit"}
    assert {"200", "401", "403", "422"} <= operation["responses"].keys()
