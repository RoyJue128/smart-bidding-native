"""在本机技能调用边界核对最小输入，并用事件控制真实任务的提交时序。
实际候选、草稿和提示一律来自 OfflineAuthor，夹具只观测和同步。
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event

from apps.api.clients.offline import OfflineAuthor
from apps.api.domain.authoring import Brief, Issue, Proposal, Root, Score

CATEGORIES = {"general", "technical", "business", "qualification", "pricing", "service"}
FACTS = {
    "powerW",
    "windMs",
    "shell",
    "certificate",
    "contract",
    "commitment",
    "catalog",
    "screenshot",
    "compatLetter",
    "compatProof",
}
TIMEOUT = 45


def _code(prefix: str, value: str) -> bool:
    return re.fullmatch(prefix + "[1-9][0-9]*", value) is not None


class Monitor:
    """只保留代号和调用次数。注入真实服务后，任何越界输入都会使验收失败。"""

    def __init__(self) -> None:
        self.local = OfflineAuthor()
        self.polling = False
        self.poll = Event()
        self.kind = ""
        self.started = Event()
        self.release = Event()
        self.finished = Event()
        self.plans = 0
        self.drafts = 0
        self.issues: set[str] = set()
        self.invalid = False

    @contextmanager
    def pause(self, kind: str) -> Iterator[None]:
        """进入后仅阻塞指定任务，退出时无条件放行，避免失败后遗留后台线程。"""
        assert not self.kind
        self.started.clear()
        self.release.clear()
        self.finished.clear()
        self.kind = kind
        try:
            yield
        finally:
            self.kind = ""
            self.release.set()

    def _block(self, kind: str) -> None:
        if self.polling and not self.poll.wait(TIMEOUT):
            self.invalid = True
            raise RuntimeError("未观察到页面查询任务")
        if self.kind == kind:
            self.started.set()
            if not self.release.wait(TIMEOUT):
                self.invalid = True
                raise RuntimeError("任务同步超时")

    def _require(self, condition: bool) -> None:
        if not condition:
            self.invalid = True
            raise AssertionError("技能输入超出代号白名单")

    def plan(self, roots: tuple[Root, ...], scores: tuple[Score, ...]) -> tuple[Proposal, ...]:
        """核对法定骨架与评分项入参，实际运行本地规划。"""
        self._require(bool(roots))
        if not self.plans:
            self._require(bool(scores))
        for node in roots:
            self._require(_code("r", node.ref) and node.category in CATEGORIES)
        for point in scores:
            self._require(_code("s", point.ref) and point.category in CATEGORIES)
            self._require(all(_code("a", code) for code in point.assets))
        self.plans += 1
        self._block("outline_plan")
        return self.local.plan(roots, scores)

    def draft(self, brief: Brief) -> str:
        """只允许本章必要的字段、引用和最多三项已清洗历史代号。"""
        self._require(brief.category in CATEGORIES and set(brief.facts) <= FACTS)
        self._require(all(_code("s", code) for code in brief.scores))
        self._require(all(_code("a", code) for code in brief.assets))
        self._require(len(brief.history) <= 3 and set(brief.history) <= {"h1", "h2", "h3"})
        self.drafts += 1
        self._block("chapter_draft")
        return self.local.draft(brief)

    def scan(self, issues: tuple[Issue, ...]) -> tuple[str, ...]:
        """校验提示与已识别问题同序同量，不能把位置代号回显为正文。"""
        for issue in issues:
            self._require(issue.kind in {"missing", "conflict"} and _code("p", issue.location))
            self.issues.add(issue.kind)
        result = self.local.scan(issues)
        self._require(len(result) == len(issues))
        for item, hint in zip(issues, result, strict=True):
            self._require(0 < len(hint) <= 200 and item.location not in hint)
        return result
