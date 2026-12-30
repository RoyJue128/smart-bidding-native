"""独立观察本地 DSH 驱动的模拟出站、前后台账和情景计数。
接收器仅在 P2 独占轮启动，不保存请求体、会话、文档或失败详情。
"""

import json
import os
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from apps.api.domain.anchors import PreviewError

OUTBOUND = {"purpose": "tender-clause-extract", "category": "clause", "anchorId": "anchor-01"}
LEDGER = {
    "purpose": OUTBOUND["purpose"],
    "orgId": "org-01",
    "actorId": "actor-01",
    "projectId": "project-01",
    "documentId": "doc-01",
    "segmentId": "anchor-01",
}
CASES = (
    "preview_ok",
    "unauthenticated",
    "stage_conflict",
    "not_allowed",
    "document_input",
    "outbound_ok",
    "no_key",
    "offline",
    "disconnected",
    "ledger_failure",
)
MAX_BYTES = 2048


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("模拟出站证据不符")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _parse(raw: bytes) -> dict[str, object]:
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(value, dict):
        raise ValueError("非对象")
    return value


def _identifier(body: dict[str, object]) -> str:
    identifier = body.get("requestId")
    if not isinstance(identifier, str) or str(UUID(identifier)) != identifier:
        raise ValueError("请求代号无效")
    return identifier


def _outbound_id(body: dict[str, object]) -> str:
    identifier = _identifier(body)
    _require(body == {**OUTBOUND, "requestId": identifier})
    return identifier


def _ledger_entry(body: dict[str, object], phase: str) -> tuple[str, datetime]:
    identifier = _identifier(body)
    at = body.get("at")
    if not isinstance(at, str):
        raise ValueError("时间缺失")
    instant = datetime.fromisoformat(at)
    _require("T" in at and instant.utcoffset() == UTC.utcoffset(None))
    expected: dict[str, object] = {
        **LEDGER,
        "requestId": identifier,
        "at": at,
        "phase": phase,
        "redacted": True,
    }
    if phase == "end":
        latency = body.get("latencyMs")
        _require(type(latency) is int and latency >= 0)
        expected.update(status="success", latencyMs=latency)
    _require(body == expected and body.get("redacted") is True)
    return identifier, instant


class Evidence:
    def __init__(self) -> None:
        self.results: list[tuple[str, int, int]] = []
        self.started: tuple[str, datetime] | None = None
        self.sent = 0
        self.closed = False
        self.failed_start = False
        self.invalid = False

    def record(self, path: str, body: dict[str, object]) -> int:
        """输入路径及解码对象，返回接收状态。越序、重复或非白名单内容抛 ValueError。"""
        _require(len(self.results) < len(CASES))
        case = CASES[len(self.results)]
        if path == "/case":
            self._case(case, body)
            return 204
        if case == "ledger_failure":
            _require(path == "/ledger" and not self.failed_start)
            identifier, _ = _ledger_entry(body, "start")
            _require(self.started is not None and identifier != self.started[0])
            self.failed_start = True
            return 503
        _require(case == "outbound_ok" and not self.closed)
        if self.started is None:
            _require(path == "/ledger")
            self.started = _ledger_entry(body, "start")
        elif self.sent == 0:
            _require(path == "/outbound" and _outbound_id(body) == self.started[0])
            self.sent += 1
        else:
            _require(path == "/ledger")
            identifier, at = _ledger_entry(body, "end")
            _require(identifier == self.started[0] and at >= self.started[1])
            self.closed = True
        return 204

    def _case(self, case: str, body: dict[str, object]) -> None:
        executed = body.get("executed")
        requests = body.get("requests")
        if type(executed) is not int or type(requests) is not int:
            raise ValueError("计数无效")
        _require(set(body) == {"case", "executed", "requests"} and body["case"] == case)
        _require(executed == int(case in ("preview_ok", "outbound_ok")))
        _require(requests == (self.sent if case == "outbound_ok" else 0))
        if case == "outbound_ok":
            _require(self.sent == 1 and self.closed)
        if case == "ledger_failure":
            _require(self.failed_start)
        self.results.append((case, executed, requests))

    def finish(self) -> None:
        """验证完整情景和独立接收结果，证据缺失或拒收时抛 ValueError。"""
        _require(not self.invalid and len(self.results) == len(CASES))


def _handler(evidence: Evidence) -> type[BaseHTTPRequestHandler]:
    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            # 标准访问日志会复述不可信输入，拒绝时只记录失败标记。
            if self.command != "POST":
                evidence.invalid = True

        def do_POST(self) -> None:
            try:
                self.connection.settimeout(3)
                size = int(self.headers.get("Content-Length", "0"))
                _require(0 < size <= MAX_BYTES)
                _require(self.headers.get_content_type() == "application/json")
                status = evidence.record(self.path, _parse(self.rfile.read(size)))
            except (ValueError, RecursionError, OSError):
                evidence.invalid = True
                status = 400
            self.send_response(status)
            self.end_headers()

    return Receiver


def _exercise() -> None:
    evidence = Evidence()
    with HTTPServer(("127.0.0.1", 0), _handler(evidence)) as server:
        _require(server.server_port not in {3000, 3737, 5003, 8080, 8443, 55432})
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            os.environ["M0_RECEIVER_URL"] = url
            result = subprocess.run(
                ["pnpm", "--dir", "apps/web", "run", "m0:guard"],
                timeout=180,
                check=False,
            )
        finally:
            os.environ.pop("M0_RECEIVER_URL", None)
            server.shutdown()
            thread.join()
    _require(result.returncode == 0)
    evidence.finish()
    print(json.dumps({"P2": evidence.results, "received": evidence.sent}))


@pytest.mark.parametrize(
    "invalid",
    [
        {"case": "preview_ok", "executed": True, "requests": 0},
        {"case": "preview_ok", "executed": 1, "requests": 1},
        {"case": "preview_ok", "executed": 1, "requests": 0, "extra": "unsafe"},
        {"case": "offline", "executed": 0, "requests": 0},
    ],
)
def test_case_requires_actual_counts_and_order(invalid: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        Evidence().record("/case", invalid)


def test_cannot_send_without_a_ledger_or_claim_missing_cases() -> None:
    evidence = Evidence()
    with pytest.raises(ValueError):
        evidence.record("/outbound", {})
    with pytest.raises(ValueError):
        evidence.finish()


def test_fixture_blocks_duplicate_keys() -> None:
    with pytest.raises(ValueError):
        _parse(b'{"executed":1,"executed":0}')


@pytest.mark.parametrize("extra", [{"prompt": "unsafe"}, {"requestId": "not-a-uuid"}])
def test_reject_unapproved_outbound_fields(extra: dict[str, str]) -> None:
    body: dict[str, object] = {"requestId": str(uuid4()), **OUTBOUND, **extra}
    with pytest.raises(ValueError):
        _outbound_id(body)


def test_ledger_rejects_unredacted_records() -> None:
    start = {
        **LEDGER,
        "requestId": str(uuid4()),
        "phase": "start",
        "redacted": False,
        "at": datetime.now(UTC).isoformat(),
    }
    with pytest.raises(ValueError):
        _ledger_entry(start, "start")


@pytest.mark.parametrize(
    ("context", "tool", "status", "code"),
    [
        ("anonymous", "preview", 401, "UNAUTHENTICATED"),
        ("other_org", "preview", 403, "FORBIDDEN"),
        ("stage_conflict", "preview", 409, "STAGE_CONFLICT"),
        ("member", "export", 403, "FORBIDDEN"),
    ],
)
def test_tool_and_page_share_authorization(
    context: str,
    tool: str,
    status: int,
    code: str,
    isolated_api: tuple[TestClient, Callable[[str], None]],
) -> None:
    client, invoke = isolated_api
    response = client.get(
        "/api/projects/project-01/previews", params={"anchorId": "anchor-01", "revision": 1}
    )
    if context == "member":
        assert response.status_code == 200
    else:
        assert response.status_code == status
        assert response.json()["code"] == code
    with pytest.raises(PreviewError) as failure:
        invoke(tool)
    assert failure.value.code == code


if __name__ == "__main__":
    _exercise()
