# 用当前任务的授权快照包装各技能，逐章或逐项调用。适配器只接收原有最小输入。
# 规则仍在本机执行，模型输出必须回到原领域校验器，不接触事务、文件或写入动作。
from dataclasses import dataclass, field, replace
from decimal import Decimal

from apps.api.domain.authoring import Author, Brief, Issue, Proposal, Root, Score
from apps.api.domain.contracts import percentage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Advisor
from apps.api.domain.online import Point
from apps.api.domain.review import CheckSummary, Reviewer
from apps.api.domain.tenders import Candidate, Extractor, Line
from apps.api.services.outbound import EXTRACT, SCAN, Run


@dataclass
class Chapters:
    run: Run
    local: Extractor
    part: int = 0
    suggested: set[str] = field(default_factory=set)

    def extract(self, lines: tuple[Line, ...]) -> tuple[Candidate, ...]:
        """按章叠加已核验的匿名候选。缺项仍保留本机判断，禁止越权加分、改类或改写红线。"""
        self.part += 1
        original = self.local.extract(lines)
        lookup = {item.ref: item for item in original}
        available = {
            line.ref
            for line in lines
            if not line.template and not line.fields and line.action != "delete"
        }
        proposals = self.run.call(
            EXTRACT,
            self.part,
            lambda api: api.extract(lines),
            lambda: (),
            refs=frozenset(available),
        )
        for item in proposals:
            if (
                not isinstance(item, Candidate)
                or item.ref not in available
                or item.ref in self.suggested
                or item.ref in self.run.fallback_refs
            ):
                raise BusinessError(Code.BAD)
            if item.ref not in lookup:
                if item.table not in {"metadata", "qualification", "scoring", "supply"}:
                    raise BusinessError(Code.BAD)
                lookup[item.ref] = replace(item, confidence=None)
                self.suggested.add(item.ref)
                continue
            old = lookup[item.ref]
            if (item.table, item.section) != (old.table, old.section) or item.table in {
                "redlines",
                "templates",
            }:
                raise BusinessError(Code.BAD)
            confidence = None
            if old.confidence is not None and item.confidence is not None:
                value = min(percentage(old.confidence), percentage(item.confidence), Decimal("80"))
                confidence = str(value)
            lookup[item.ref] = replace(old, confidence=confidence)
            self.suggested.add(item.ref)
        return tuple(lookup.values())


@dataclass(frozen=True)
class Advice:
    run: Run
    local: Advisor
    part: int
    points: tuple[Point, ...] = ()

    def advise(self, skill: str, rule: str, risk: str, missing: tuple[str, ...]) -> str:
        """仅处理本机已识别的红黄项，返回待核建议。技能不适用时拒绝。"""
        if risk not in {"red", "amber"}:
            raise BusinessError(Code.BAD)
        return self.run.call(
            skill,
            self.part,
            lambda api: api.advise(skill, rule, risk, missing),
            lambda: self.local.advise(skill, rule, risk, missing),
            points=self.points,
        )


@dataclass(frozen=True)
class Writing:
    run: Run
    local: Author
    part: int = 1
    points: tuple[Point, ...] = ()

    # 仅正式任务可在闭账后用本机建议替代拒收的草稿。直接调用继续抛错。
    draft_fallback: bool = False

    def plan(self, roots: tuple[Root, ...], scores: tuple[Score, ...]) -> tuple[Proposal, ...]:
        """按骨架和已核准评分映射返回候选，调用失败抛业务异常。"""
        return self.run.call(
            "outline-planner",
            1,
            lambda api: api.plan(roots, scores),
            lambda: self.local.plan(roots, scores),
            points=self.points,
        )

    def draft(self, brief: Brief) -> str:
        """仅接收本章脱敏类别和临时引用，返回独立草稿或抛业务异常。"""
        return self.run.call(
            "section-draft-writer",
            self.part,
            lambda api: api.draft(brief),
            lambda: self.local.draft(brief),
            allow_rejected=self.draft_fallback,
            points=self.points,
        )

    def scan(self, issues: tuple[Issue, ...]) -> tuple[str, ...]:
        """按既有问题顺序取提示，无问题不调用，失败抛业务异常。"""
        if not issues:
            return ()
        return self.run.call(
            SCAN, self.part, lambda api: api.scan(issues), lambda: self.local.scan(issues)
        )


@dataclass(frozen=True)
class Summary:
    run: Run
    local: Reviewer

    def brief(self, checks: tuple[CheckSummary, ...]) -> str:
        """仅以本机五检统计生成简报。无权改动问题清单或放行决定。"""
        return self.run.call(
            "supervisor-review-brief",
            1,
            lambda api: api.brief(checks),
            lambda: self.local.brief(checks),
        )
