"""校验 M1 的公开业务契约与正式装配结果一致。
保留独立的 M0 预览契约，不从业务契约反推验收预期。
"""

import json
from pathlib import Path

from apps.api.domain.errors import Code
from apps.api.main import create_workbench
from apps.api.routers.errors import problem
from apps.api.routers.schemas import error_response
from apps.api.services.preview import Failure

CONTRACT = Path("apps/contracts/workbench.json")


def test_business_contract_matches_workbench() -> None:
    expected = json.loads(CONTRACT.read_bytes())
    assert expected["info"]["version"] == "1.0.0"
    assert expected == create_workbench().openapi()
    paths = expected["paths"]
    assert "post" in paths["/login"]
    assert {"post", "get"} <= paths["/api/projects"].keys()
    for route in ("cancellations", "retries"):
        assert "post" in paths["/api/jobs/{identifier}/" + route]
    assert "post" in paths["/api/projects/{identifier}/assistant-requests"]
    assert "get" in paths["/api/projects/{identifier}/stages/{number}"]
    assert "get" in paths["/api/settings/records"]


def test_stage_hint_matches_preview_and_workbench() -> None:
    expected = {
        "code": "STAGE_CONFLICT",
        "message": "当前阶段尚未开放，请先完成前置步骤。",
        "detail": {},
    }
    for response in (error_response(Failure.STAGE_CONFLICT), problem(Code.STAGE)):
        assert response.status_code == 409
        assert json.loads(bytes(response.body)) == expected
