#!/usr/bin/env python3
"""GitHub CI 上的 PR 门禁：和本地 pre-commit 同一套规则，在服务器上再查一遍，防止本地被绕过。

用法：python3 scripts/gates/check_pr.py --base <基线SHA> --head <PR头SHA> --branch <PR分支名> --labels a,b
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import rules  # noqa: E402
import secrets_scan  # noqa: E402
from gitutil import changes, exists_at, git, parse_name_status, read_at  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--branch", required=True)
    ap.add_argument("--labels", default="")
    args = ap.parse_args()

    merge_base = git("merge-base", args.base, args.head).strip()
    name_status = changes(merge_base, args.head)
    paths = [p for _, p, _ in name_status]
    labels = {x.strip() for x in args.labels.split(",") if x.strip()}
    prefix, _ = rules.split_branch(args.branch)

    print(f"分支={args.branch} 基线={merge_base[:8]} 头={args.head[:8]} 改动文件={len(paths)}")
    errors: list[str] = []
    errors += rules.check_scope(args.branch, paths)
    errors += rules.check_document_status(args.branch, name_status, lambda p: read_at(args.head, p))
    if prefix == "gov" and rules.GOVERNANCE_LABEL not in labels:
        errors.append(f"gov/ 分支修改的是规则和门禁，PR 必须由项目负责人打上 `{rules.GOVERNANCE_LABEL}` 标签")

    # 修 Bug 锁测试：逐个提交检查，防止"先新增测试、后面再偷偷改它"
    for sha in git("rev-list", "--no-merges", f"{merge_base}..{args.head}").split():
        per_commit = parse_name_status(git("diff-tree", "--no-commit-id", "--name-status", "-r", "-M", sha))
        for e in rules.check_fix_lock(args.branch, per_commit):
            errors.append(f"提交 {sha[:8]}：{e}")

    errors += rules.check_chain(
        args.branch,
        paths,
        lambda p: exists_at(merge_base, p),
        lambda p: read_at(args.head, p),
    )
    errors += secrets_scan.check_files(paths)
    errors += secrets_scan.check_added_lines(
        secrets_scan.parse_unified_diff(git("diff", "-U0", "--no-color", f"{merge_base}...{args.head}"))
    )

    if errors:
        print("❌ PR 门禁未通过：")
        for e in errors:
            print(f"   - {e}")
        return 1
    print("✅ PR 门禁通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
