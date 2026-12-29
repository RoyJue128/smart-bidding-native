"""调用 git 的小工具（pre-commit 和 CI 共用）。"""
from __future__ import annotations

import subprocess
from typing import Optional


def git(*args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：{result.stderr.strip()}")
    return result.stdout


def parse_name_status(text: str) -> list[tuple[str, str, Optional[str]]]:
    """解析 `git diff --name-status -M` 输出为 (状态, 路径, 改名前路径)。"""
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0]
        if status.startswith(("R", "C")) and len(parts) >= 3:
            rows.append((status, parts[2], parts[1]))
        else:
            rows.append((status, parts[-1], None))
    return rows


def exists_at(ref: str, path: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{ref}:{path}"], capture_output=True).returncode == 0


def read_at(ref: str, path: str) -> Optional[str]:
    result = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None
