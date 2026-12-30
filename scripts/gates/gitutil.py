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
    if "\0" in text:  # -z 不转义中文，也能保留文件名中的制表符和换行
        fields = iter(text.removesuffix("\0").split("\0"))
        for status in fields:
            old = next(fields) if status.startswith(("R", "C")) else None
            rows.append((status, next(fields), old))
        return rows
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


def changes(*revisions: str) -> list[tuple[str, str, Optional[str]]]:
    return parse_name_status(git("diff", "--name-status", "-z", "-M", *revisions, "--"))


def exists_at(ref: str, path: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{ref}:{path}"], capture_output=True).returncode == 0


def read_at(ref: str, path: str) -> Optional[str]:
    """只读取普通制品文件。空 ref 表示暂存区，不能把符号链接目标当成正文。"""
    listing = ("ls-tree", "-z", ref) if ref else ("ls-files", "--stage", "-z")
    entry = git("--literal-pathspecs", *listing, "--", path)
    if not entry.startswith(("100644 ", "100755 ")):
        return None
    return git("cat-file", "blob", f"{ref}:{path}")
