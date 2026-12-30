#!/usr/bin/env python3
"""按推送的提交（不是工作区或暂存区）复查状态，保留 main 禁推规则。"""
from __future__ import annotations

import sys

import document_status
import rules
from gitutil import changes, git, read_at


def check_update(local_ref: str, sha: str, remote_ref: str) -> list[str]:
    if remote_ref == "refs/heads/main":
        return ["禁止直接推送到 main。请推送你的分支并开 PR，由项目负责人合并。"]
    if not sha.strip("0") or not remote_ref.startswith("refs/heads/"):
        return []  # 删除非 main 分支或推送标签
    branches = {ref.removeprefix("refs/heads/") for ref in (local_ref, remote_ref) if ref.startswith("refs/heads/")}
    branches = {branch for branch in branches if rules.split_branch(branch)[0] in document_status.FORMATS}
    if not branches:
        return []
    # 新建远程分支时 remote_sha 全零；后续推送也必须覆盖 PR 的完整差异。
    for main in ("refs/remotes/origin/main", "refs/heads/main"):
        base = git("merge-base", main, sha, check=False).strip()
        if base:
            break
    else:
        return ["找不到与 main 的共同基线，请先 git fetch origin main 再推送"]
    diff = changes(base, sha)
    errors = []
    for branch in sorted(branches):
        errors.extend(rules.check_document_status(branch, diff, lambda p: read_at(sha, p)))
    return errors


def main() -> int:
    errors = []
    for line in sys.stdin:
        local_ref, sha, remote_ref, _ = line.split()
        errors.extend(check_update(local_ref, sha, remote_ref))
    for error in errors:
        print(f"❌ [门禁] {error}", file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
