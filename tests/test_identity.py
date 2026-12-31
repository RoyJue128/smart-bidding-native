# 从正式装配入口验证未登录访问及同源保护。
# 不启动网络，不依赖已有用户或真实认证数据。
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from apps.api.domain.errors import BusinessError, Code
from apps.api.main import create_workbench
from tests.m1.fixtures import login, workbench

ORIGIN = "http://127.0.0.1:8123"


@pytest.mark.parametrize(
    "path",
    [
        "/projects",
        "/projects/1",
        "/api/projects",
        "/assets/client.js",
        "/api/settings/records",
        "/api/jobs/3",
        "/docs",
        "/openapi.json",
        "/api/sessions/current",
        "/api/projects/3/previews",
    ],
)
def test_login_required(path: str) -> None:
    client = TestClient(create_workbench(origin=ORIGIN), base_url=ORIGIN)
    response = client.get(path)
    assert response.status_code == 401
    assert "no-store" in response.headers["cache-control"]
    assert "style-src 'self'" in response.headers["content-security-policy"]
    assert "unsafe-inline" not in response.headers["content-security-policy"]
    if path.startswith("/api/"):
        assert response.json()["code"] == "UNAUTHENTICATED"


def test_no_public_registration_or_foreign_login() -> None:
    client = TestClient(create_workbench(origin=ORIGIN), base_url=ORIGIN)
    assert client.get("/health").status_code == 200
    assert client.post("/signup").status_code == 401
    assert client.post("/login", headers={"Origin": "https://example.com"}).status_code == 403
    assert client.post("/login", headers={"Origin": ORIGIN}, json={}).status_code == 422


def test_login_failure_then_retry_and_logout() -> None:
    with workbench() as (client, _, provider):
        provider.authenticate.side_effect = BusinessError(Code.LOGIN)
        failed = login(client)
        assert failed.status_code == 401 and failed.json()["code"] == "LOGIN_FAILED"
        assert failed.json()["detail"] == {} and "重试" in failed.json()["message"]
        assert "set-cookie" not in failed.headers
        assert client.get("/api/sessions/current").status_code == 401
        provider.authenticate.side_effect = None
        success = login(client)
        assert success.status_code == 200
        member = success.json()
        assert set(member) == {"id", "alias", "expiresAt"}
        cookie = success.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie
        assert client.get("/api/sessions/current").json() == member
        assert client.delete(f"/api/sessions/{uuid4()}").status_code == 403
        assert client.delete("/api/sessions/" + member["id"]).status_code == 204
        assert client.get("/api/sessions/current").status_code == 401


def test_no_identity_or_org_can_be_set_in_project_form() -> None:
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        for field in ("org_id", "actorId", "role", "owner_user_id"):
            payload = {"requestId": str(uuid4()), "title": "验收项目", field: "不可采信"}
            response = client.post("/api/projects", json=payload)
            assert response.status_code == 422
            assert response.json()["code"] == "INVALID_REQUEST"
            assert "不可采信" not in response.text
        tx.new_project.assert_not_called()
        tx.enqueue.assert_not_called()


def test_expired_navigation_sends_member_to_login() -> None:
    client = TestClient(create_workbench(origin=ORIGIN), base_url=ORIGIN)
    response = client.get("/projects", headers={"Sec-Fetch-Dest": "document"})
    assert response.status_code == 401
    assert "url=/login" in response.text and "登录已失效" in response.text
    assert client.get("/login").status_code == 200
