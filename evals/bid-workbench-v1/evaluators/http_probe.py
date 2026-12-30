"""Suite D: Stdlib-only black-box HTTP contract probe for M0-M7 local acceptance."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import EvalResult, load_json

SECRET_RE = re.compile(r"sk-[A-Za-z0-9_-]{20,}|LTAI[0-9A-Za-z]{12,24}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
CHINESE_RE = re.compile(r"[\u4e00-\u9fff]")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Capture 3xx redirects without automatically following them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def _http_request(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], str]:
    opener = urllib.request.build_opener(_NoRedirectHandler())
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json, text/html"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers.items()), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        text = err.read().decode("utf-8", errors="replace")
        return err.code, dict(err.headers.items()), text


def run_live_http_probes(base_url: str, eval_dir: Path) -> list[EvalResult]:
    """Run black-box HTTP probes against a locally running workbench instance."""
    adversarial = load_json(eval_dir / "fixtures/adversarial_cases.json")
    contract = adversarial["error_envelope_contract"]
    banned_tokens = adversarial["ux_copy_rules"]["banned_user_error_tokens"]
    base = base_url.rstrip("/")
    results: list[EvalResult] = []

    # HTTP-01: /health public availability & zero leakage
    try:
        status, _, text = _http_request(f"{base}/health")
        has_leak = bool(SECRET_RE.search(text)) or any(tok in text for tok in banned_tokens)
        ok = status == 200 and not has_leak
        results.append(
            EvalResult(
                "HTTP-01",
                "live_http",
                "M0",
                "公开健康检查 /health 可达且无内部细节泄露",
                ok,
                f"status={status}, body_len={len(text)}, leak={has_leak}",
            )
        )
    except Exception as exc:  # noqa: BLE001
        results.append(EvalResult("HTTP-01", "live_http", "M0", "公开健康检查 /health 可达且无内部细节泄露", False, f"请求失败: {exc}"))
        return results

    # HTTP-02: Unauthenticated wall on protected routes
    unauth_failures: list[str] = []
    for path in contract["protected_probe_paths"]:
        try:
            status, headers, _ = _http_request(f"{base}{path}")
            loc = headers.get("Location", headers.get("location", ""))
            is_blocked = status == 401 or (status in (301, 302, 303, 307, 308) and "/login" in loc)
            if not is_blocked:
                unauth_failures.append(f"{path} -> {status} (Location={loc})")
        except Exception as exc:  # noqa: BLE001
            unauth_failures.append(f"{path} -> err:{exc}")
    results.append(
        EvalResult(
            "HTTP-02",
            "live_http",
            "M1",
            "未登录访问受保护路由一律拦截（401 或跳 /login）",
            len(unauth_failures) == 0,
            "全部受保护探测路径均正确拦截" if not unauth_failures else "; ".join(unauth_failures),
        )
    )

    # HTTP-03: Unified Chinese error envelope & zero stack traces
    try:
        status, _, text = _http_request(f"{base}/api/projects")
        envelope_errors: list[str] = []
        if status != 401:
            envelope_errors.append(f"期望 401 实际 {status}")
        if any(tok in text for tok in banned_tokens):
            envelope_errors.append("响应含英文堆栈或底层驱动关键字")
        try:
            parsed = json.loads(text)
            for key in contract["required_keys"]:
                if key not in parsed:
                    envelope_errors.append(f"错误信封缺少字段 {key}")
            if not CHINESE_RE.search(str(parsed.get("message", ""))):
                envelope_errors.append("错误信封 message 非中文提示")
        except json.JSONDecodeError:
            envelope_errors.append("401 响应非合法 JSON")
        results.append(
            EvalResult(
                "HTTP-03",
                "live_http",
                "M1",
                "API 错误信封 {code,message,detail} 中文规范无堆栈",
                len(envelope_errors) == 0,
                "错误信封结构与中文提示符合契约" if not envelope_errors else "; ".join(envelope_errors),
            )
        )
    except Exception as exc:  # noqa: BLE001
        results.append(EvalResult("HTTP-03", "live_http", "M1", "API 错误信封规范校验", False, f"请求失败: {exc}"))

    # HTTP-04: /login page zero secret exposure & no public registration
    try:
        status, _, text = _http_request(f"{base}/login")
        login_issues: list[str] = []
        if status != 200:
            login_issues.append(f"/login 返回 {status}")
        if SECRET_RE.search(text):
            login_issues.append("/login 页面疑似泄露密钥")
        if "立即注册" in text or "免费注册" in text or "sign up" in text.lower():
            login_issues.append("/login 页面出现疑似公开注册入口")
        results.append(
            EvalResult(
                "HTTP-04",
                "live_http",
                "M1",
                "登录页无公开注册且零明文密钥暴露",
                len(login_issues) == 0,
                "/login 200 OK 且无公开注册与密钥泄露" if not login_issues else "; ".join(login_issues),
            )
        )
    except Exception as exc:  # noqa: BLE001
        results.append(EvalResult("HTTP-04", "live_http", "M1", "登录页合规检查", False, f"请求失败: {exc}"))

    return results
