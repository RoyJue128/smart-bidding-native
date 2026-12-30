"""阶段制品的文件名与头部格式。提交、推送、PR 和合并后更新共用。"""
from __future__ import annotations

import re
from typing import Optional

FORMATS = {
    "intent": ("intent", ".md"),
    "spec": ("specs", ".spec.md"),
    "plan": ("plans", ".plan.md"),
}


def stage(path: str) -> Optional[str]:
    folder, _, name = path.partition("/")
    if "/" in name or name in ("TEMPLATE.md", "README.md"):
        return None
    for prefix, (directory, suffix) in FORMATS.items():
        if folder == directory and name.endswith(suffix):
            return prefix
    return None


# 只读标题后连续的模板元信息。空行、正文、注释和代码块都会结束元信息。
META = re.compile(r"[ \t]*(?:作者|源自 intent|应用的规则|状态)[ \t]*[：:]")
FIELD = re.compile(r"(?:^|[｜|])[ \t]*状态[ \t]*[：:][ \t]*([^｜|\r\n]*)")


def status_field(text: str) -> Optional[tuple[int, int]]:
    """返回唯一状态值在原文中的范围，避免重新排版或改写换行符。"""
    offset = 1 if text.startswith("\ufeff") else 0
    if text.startswith("# ", offset):
        offset = text.find("\n") + 1
    field = None
    while META.match(text, offset):
        end = text.find("\n", offset)
        line = text[offset:] if end == -1 else text[offset:end]
        for match in FIELD.finditer(line):
            if field is not None:
                return None
            start = offset + match.start(1)
            field = (start, start + len(match.group(1).rstrip(" \t")))
        if end == -1:
            break
        offset = end + 1
    return field


def status(text: str) -> Optional[str]:
    field = status_field(text)
    return text[slice(*field)] if field else None


def approve(text: str) -> str:
    field = status_field(text)
    if field and text[slice(*field)] in ("草稿", "待审批"):
        start, end = field
        return text[:start] + "已批准" + text[end:]
    return text
