"""提交、推送和 PR 门禁共用的阶段制品路径与头部状态解析。"""
from __future__ import annotations

import re
from typing import Optional

FORMATS = {
    "intent": ("intent", ".md"),
    "spec": ("specs", ".spec.md"),
    "plan": ("plans", ".plan.md"),
}


def is_architecture(path: str) -> bool:
    return path.startswith("plans/") and path.count("/") == 1 and path.endswith(".architecture.md")


def stage(path: str) -> Optional[str]:
    folder, _, name = path.partition("/")
    if "/" in name or name in ("TEMPLATE.md", "README.md"):
        return None
    if is_architecture(path):
        return "plan"
    for prefix, (directory, suffix) in FORMATS.items():
        if folder == directory and name.endswith(suffix):
            return prefix
    return None


# 只读标题后连续的模板元信息。空行、正文、注释和代码块都会结束元信息。
META = re.compile(r"[ \t]*(?:作者|源自 intent|应用的规则|状态)[ \t]*[：:]")
FIELD = re.compile(r"(?:^|[｜|])[ \t]*状态[ \t]*[：:][ \t]*([^｜|\r\n]*)")


def status(text: str) -> Optional[str]:
    """状态缺失或重复时返回 None，正文中的示例不参与校验。"""
    field = None
    for index, line in enumerate(text.removeprefix("\ufeff").splitlines()):
        if index == 0 and line.startswith("# "):
            continue
        if not META.match(line):
            break
        for match in FIELD.finditer(line):
            if field is not None:
                return None
            field = match.group(1).rstrip(" \t")
    return field
