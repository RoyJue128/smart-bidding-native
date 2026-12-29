#!/usr/bin/env python3
"""本地提交门禁（由 .githooks/pre-commit 调用）。

拦截：直接在 main 提交 / 分支越权改目录 / 跳过上一阶段 / fix 分支改测试 / 密钥与个人信息。
没有任何环境变量可以绕过；改受保护文件请走 gov/ 分支。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rules  # noqa: E402
import secrets_scan  # noqa: E402
from gitutil import exists_at, git, parse_name_status  # noqa: E402


def main() -> int:
    branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
    name_status = parse_name_status(git("diff", "--cached", "--name-status", "-M"))
    if not name_status:
        return 0
    if branch in ("main", "master", "HEAD"):
        print("❌ [门禁] 不允许直接在 main 上提交。请先建分支，例如：git switch -c intent/<名称>")
        return 1

    paths = [p for _, p, _ in name_status]
    base = "main" if exists_at("main", "AGENTS.md") else "HEAD"

    def read_staged(path: str):
        try:
            return git("show", f":{path}")
        except RuntimeError:
            return None

    errors: list[str] = []
    errors += rules.check_scope(branch, paths)
    errors += rules.check_fix_lock(branch, name_status)
    errors += rules.check_chain(branch, paths, lambda p: exists_at(base, p), read_staged)
    errors += secrets_scan.check_files(paths)
    errors += secrets_scan.check_added_lines(
        secrets_scan.parse_unified_diff(git("diff", "--cached", "-U0", "--no-color"))
    )

    if errors:
        print(f"❌ [门禁] 分支 {branch} 的这次提交被拦下：")
        for e in errors:
            print(f"   - {e}")
        return 1
    print(f"✅ [门禁] 分支 {branch}：{len(paths)} 个文件检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
