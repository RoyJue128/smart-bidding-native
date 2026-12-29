"""扫描新增内容里的密钥和个人信息（本地 pre-commit 与 CI 共用）。"""
from __future__ import annotations

import re
from typing import Iterable

BLOCKED_FILE_RES = (
    re.compile(r"(^|/)\.env($|\.)"),
    re.compile(r"\.(pem|key|p12|pfx)$"),
    re.compile(r"(^|/)id_(rsa|ed25519|ecdsa)$"),
)
ALLOWED_FILES = (".env.example",)

SECRET_PATTERNS = (
    ("OpenAI/DeepSeek 类 API Key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("阿里云 AccessKey ID", re.compile(r"LTAI[0-9A-Za-z]{12,24}")),
    ("AWS Access Key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("GitHub Token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("私钥", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("JWT", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
)

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
SAFE_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "users.noreply.github.com")
LOCKFILES = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "uv.lock", "package.json")
EMAIL_SCAN_EXT = (".md", ".json", ".yaml", ".yml", ".csv", ".txt")


def check_files(paths: Iterable[str]) -> list[str]:
    errors = []
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        if name in ALLOWED_FILES:
            continue
        if any(r.search(path) for r in BLOCKED_FILE_RES):
            errors.append(f"禁止提交密钥/环境变量文件：`{path}`")
    return errors


def check_added_lines(added: Iterable[tuple[str, str]]) -> list[str]:
    """added: (文件路径, 新增的一行)。"""
    errors = []
    for path, line in added:
        name = path.rsplit("/", 1)[-1]
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                errors.append(f"`{path}` 疑似包含{label}")
        if name in LOCKFILES:
            continue
        if PHONE_RE.search(line):
            errors.append(f"`{path}` 疑似包含真实手机号（测试数据请写成 138****0000 这类明显假号码）")
        if path.endswith(EMAIL_SCAN_EXT):
            for m in EMAIL_RE.finditer(line):
                if not m.group(1).lower().endswith(SAFE_EMAIL_DOMAINS):
                    errors.append(f"`{path}` 疑似包含真实邮箱 `{m.group(0)}`（示例请用 @example.com）")
    return errors


def parse_unified_diff(diff_text: str) -> list[tuple[str, str]]:
    """从 `git diff -U0` 输出里取出 (文件, 新增行)。"""
    added = []
    current = ""
    for raw in diff_text.splitlines():
        if raw.startswith("+++ "):
            current = raw[6:] if raw.startswith("+++ b/") else ""
        elif raw.startswith("+") and not raw.startswith("+++") and current:
            added.append((current, raw[1:]))
    return added
