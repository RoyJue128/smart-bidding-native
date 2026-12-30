"""阶段分支、目录权限与制品链规则。

本地 pre-commit（scripts/gates/precommit.py）和 GitHub CI（scripts/gates/check_pr.py）共用这一份规则，
保证"本地拦什么、服务器拦什么"完全一致。只用 Python 标准库。
"""
from __future__ import annotations

import re
from typing import Callable, Iterable, Optional

import document_status

# 各阶段制品目录
STAGE_DIRS = ("intent/", "specs/", "plans/", "evals/", "lessons/")

# 受保护路径：只能在 gov/ 分支修改，且 PR 必须带 governance-approved 标签
HARD_PROTECTED = (
    ".githooks/",
    ".github/",
    ".agents/",
    "scripts/gates/",
    "scripts/loop/",
    "scripts/tests/",
    "sample_data/",
    "REVIEW.md",
)

GOVERNANCE_LABEL = "governance-approved"

# 每种分支前缀：allow=只能改这些；deny=除这些以外都能改
PREFIX_RULES: dict[str, dict[str, tuple[str, ...]]] = {
    "intent": {"allow": ("intent/",)},
    "spec": {"allow": ("specs/",)},
    "plan": {"allow": ("plans/",)},
    "eval": {"allow": ("evals/",)},
    "ops": {
        "allow": (
            "scripts/deploy/",
            "scripts/monitor/",
            "deploy/",
            "lessons/",
            "bands.yaml",
            "Makefile",
            "AGENTS.md",
        )
    },
    "feat": {"deny": ("intent/", "specs/", "evals/", "lessons/") + HARD_PROTECTED},
    "fix": {"deny": ("intent/", "specs/", "evals/", "lessons/") + HARD_PROTECTED},
    "gov": {},
}

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")

TEST_PATTERNS = tuple(
    re.compile(p)
    for p in (
        r"^tests/",
        r"(^|/)__tests__/",
        r"(^|/)test_[^/]+\.py$",
        r"(^|/)[^/]+_test\.(py|go)$",
        r"(^|/)[^/]+\.(test|spec)\.[cm]?[jt]sx?$",
    )
)


def split_branch(branch: str) -> tuple[Optional[str], Optional[str]]:
    """'spec/bid-check' -> ('spec', 'bid-check')；不符合 前缀/名称 格式时返回 (None, None)。"""
    if "/" not in branch:
        return None, None
    prefix, slug = branch.split("/", 1)
    return prefix, slug


def _matches(path: str, prefixes: Iterable[str]) -> bool:
    return any(path == p or path.startswith(p) for p in prefixes)


def is_template(path: str) -> bool:
    return any(path.startswith(d) for d in STAGE_DIRS) and path.rsplit("/", 1)[-1] in ("TEMPLATE.md", "README.md")


def is_protected(path: str) -> bool:
    return _matches(path, HARD_PROTECTED) or is_template(path)


def is_test_file(path: str) -> bool:
    return any(p.search(path) for p in TEST_PATTERNS)


def check_branch_name(branch: str) -> list[str]:
    prefix, slug = split_branch(branch)
    if prefix not in PREFIX_RULES:
        allowed = "、".join(f"{p}/<名称>" for p in PREFIX_RULES)
        return [f"分支名 `{branch}` 不合规。允许的分支：{allowed}"]
    if not slug or not SLUG_RE.match(slug):
        return [f"分支名 `{branch}` 的名称部分只能用小写字母、数字和连字符（例如 {prefix}/bid-risk-scan）"]
    return []


def check_scope(branch: str, paths: Iterable[str]) -> list[str]:
    """检查这个分支是否只改了自己有权改的目录。"""
    errors = check_branch_name(branch)
    if errors:
        return errors
    prefix, _ = split_branch(branch)
    rule = PREFIX_RULES[prefix]
    for path in paths:
        if prefix == "gov":
            continue
        if is_protected(path):
            errors.append(f"`{path}` 是受保护文件，只能在 gov/ 分支修改并由项目负责人打上 {GOVERNANCE_LABEL} 标签")
            continue
        if "allow" in rule and not _matches(path, rule["allow"]):
            errors.append(f"{prefix}/ 分支只能修改 {', '.join(rule['allow'])}，不能改 `{path}`")
        if "deny" in rule and _matches(path, rule["deny"]):
            errors.append(f"{prefix}/ 分支不能修改 `{path}`")
    return errors


def check_fix_lock(branch: str, name_status: Iterable[tuple[str, str, Optional[str]]]) -> list[str]:
    """修 Bug 铁律：fix/ 分支可以新增测试，但不能修改、删除、改名已有测试。

    name_status: (状态, 路径, 改名前路径)，状态取 git 的 A/M/D/Rxxx。
    """
    prefix, _ = split_branch(branch)
    if prefix != "fix":
        return []
    errors = []
    for status, path, old_path in name_status:
        kind = status[:1]
        if kind in ("M", "D", "R") and (is_test_file(path) or (old_path and is_test_file(old_path))):
            errors.append(
                f"fix/ 分支禁止修改已有测试 `{old_path or path}`（状态 {status}）。"
                "先提交复现 Bug 的失败测试，再只改业务代码让它通过"
            )
    return errors


def check_document_status(
    branch: str,
    changes: Iterable[tuple[str, str, Optional[str]]],
    read: Callable[[str], Optional[str]],
) -> list[str]:
    """只约束本阶段新增、修改或改名后的制品，不扫描其他已合入的文档。"""
    prefix, slug = split_branch(branch)
    if prefix not in document_status.FORMATS:
        return []
    folder, suffix = document_status.FORMATS[prefix]
    errors = []
    for kind, path, _ in changes:
        if document_status.stage(path) != prefix:
            continue
        if kind == "D":
            if path == f"{folder}/{slug}{suffix}":
                errors.append(f"不能删除本分支的阶段制品 `{path}`")
            continue
        if document_status.status(read(path) or "") != "待审批":
            errors.append(f"`{path}` 头部必须有唯一的「状态：待审批」，请按模板修改后重新提交")
    return errors


def check_chain(
    branch: str,
    paths: Iterable[str],
    exists_at_base: Callable[[str], bool],
    read_at_head: Callable[[str], Optional[str]],
) -> list[str]:
    """制品链：每个阶段必须接在上一阶段已批准（已合入 main）的制品之后。"""
    prefix, slug = split_branch(branch)
    if check_branch_name(branch):
        return []
    paths = set(paths)
    errors: list[str] = []

    def need_in_diff(path: str) -> None:
        if path not in paths:
            errors.append(f"{prefix}/{slug} 分支必须提交 `{path}`")

    def need_on_main(path: str, why: str) -> None:
        if not exists_at_base(path):
            errors.append(f"`{path}` 还没有合入 main：{why}")

    def need_reference(path: str, ref: str) -> None:
        content = read_at_head(path)
        if content is not None and ref not in content:
            errors.append(f"`{path}` 开头必须写明来源 `{ref}`")

    if prefix == "intent":
        need_in_diff(f"intent/{slug}.md")
    elif prefix == "spec":
        need_in_diff(f"specs/{slug}.spec.md")
        need_on_main(f"intent/{slug}.md", "intent 未经项目负责人批准，不能写 spec")
        need_reference(f"specs/{slug}.spec.md", f"intent/{slug}.md")
    elif prefix == "plan":
        need_in_diff(f"plans/{slug}.plan.md")
        need_on_main(f"specs/{slug}.spec.md", "spec 未经项目负责人批准，不能写 plan")
        need_reference(f"plans/{slug}.plan.md", f"specs/{slug}.spec.md")
    elif prefix == "feat":
        need_on_main(f"plans/{slug}.plan.md", "没有被批准的 plan，不实现任何东西")
    return errors
