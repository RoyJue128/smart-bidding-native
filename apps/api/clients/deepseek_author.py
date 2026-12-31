# 只为授权目录、当前文字章和已定位的缺项或冲突生成候选。
# 不写入人工内容，不变更评分项及材料映射，不接受历史正文、金额或真实标识。
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from apps.api.clients.authoring import OfflineAuthor
from apps.api.clients.deepseek_guard import prose
from apps.api.clients.deepseek_names import Names
from apps.api.clients.deepseek_points import POINT_PROMPT, Context, context
from apps.api.clients.deepseek_wire import Calls, decode
from apps.api.domain.authoring import Brief, Issue, Proposal, Root, Score
from apps.api.domain.coverage import MAX_NODES
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import Point
from apps.api.domain.versions import placeholders

_PLAN = "outline-planner"
_DRAFT = "section-draft-writer"
_SCAN = "consistency-and-placeholder-scan"
_HINT_LIMIT = 200
_DRAFT_LIMIT = 4000
_ALIAS = re.compile(r"[rasph][1-9][0-9]{0,5}")
_PLAN_PROMPT = (
    '根据一级目录类别及评分项设计二三级大纲。仅返回 {"nodes":[{"ref":"n1","parent":"r1",'
    '"title":"技术响应","scores":["s1"],"assets":["a1"]}]}。标题用中文，最多六十字。'
    "节点按顺序从n1连续编号，父项只能是同类一级目录或该目录已生成的二级节点。"
    "无同类根可选general，否则不映射。评分项最多使用一次，原样沿用对应材料列表，"
    "仅同列表可合并，分组节点两列表均为空。没有可映射评分项返回空列表。"
)
_DRAFT_PROMPT = (
    '仅返回 {"text":"章节草稿"}。围绕本章目标撰写可供采纳的中文投标正文。'
    "按评分要求展开实施动作、步骤和验证方式，将材料主题用于解释如何核查依据。"
    "不写标题序号、金额、标识、承诺、材料代号、历史项目事实或虚构参数。"
    "证据不足保留【待补充：说明】。不超过四千字。"
)
_SCAN_PROMPT = (
    '按输入顺序逐项返回 {"hints":[{"location":"p1","kind":"missing","text":"请核对原文。"}]}。'
    "保留每项原位置代号和类别，不合并。缺项提示补充证据，冲突提示比较有效原文。"
    "文字仅用汉字和中文标点，每条最多二百字，不写代号、参数或结论。"
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class _Node(_Strict):
    ref: str
    parent: str
    title: str
    scores: list[str]
    assets: list[str]


class _Outline(_Strict):
    nodes: list[_Node] = Field(max_length=MAX_NODES)


class _Hint(_Strict):
    location: str
    kind: str
    text: str


class _Hints(_Strict):
    hints: list[_Hint]


def _aliases(values: tuple[str, ...]) -> None:
    if any(not _ALIAS.fullmatch(value) for value in values):
        raise BusinessError(Code.BAD)


def _bound(node: _Node, roots: dict[str, str], root: str, unused: dict[str, Score]) -> None:
    if not node.scores and node.assets:
        raise BusinessError(Code.BAD)
    for ref in node.scores:
        source = unused.pop(ref, None)
        if source is None or tuple(node.assets) != source.assets:
            raise BusinessError(Code.BAD)
        category = source.category if source.category in roots.values() else "general"
        if roots.get(root) != category:
            raise BusinessError(Code.BAD)


def _outline(
    raw: bytes, roots: tuple[Root, ...], scores: tuple[Score, ...]
) -> tuple[Proposal, ...]:
    nodes = _Outline.model_validate(decode(raw)).nodes
    parents = {r.ref: r.category for r in roots}
    unused = {s.ref: s for s in scores}
    children: dict[str, str] = {}
    groups: set[str] = set()
    result = []
    for index, node in enumerate(nodes, 1):
        if node.ref != f"n{index}" or not 1 <= len(node.title) <= 60:
            raise BusinessError(Code.BAD)
        prose(node.title, 60)
        if node.parent in parents:
            children[node.ref] = node.parent
        elif node.parent not in children or not node.scores:
            raise BusinessError(Code.BAD)
        if not node.scores:
            groups.add(node.ref)
        groups.discard(node.parent)
        root = children.get(node.parent, node.parent)
        _bound(node, parents, root, unused)
        result.append(
            Proposal(node.ref, node.parent, node.title, tuple(node.scores), tuple(node.assets))
        )
    if groups:
        raise BusinessError(Code.BAD)
    return tuple(result)


def _hints(raw: bytes, issues: tuple[Issue, ...]) -> tuple[str, ...]:
    rows = _Hints.model_validate(decode(raw)).hints
    if len(rows) != len(issues):
        raise BusinessError(Code.BAD)
    result = []
    for row, issue in zip(rows, issues, strict=True):
        if (row.location, row.kind) != (issue.location, issue.kind):
            raise BusinessError(Code.BAD)
        result.append(prose(row.text, _HINT_LIMIT))
    return tuple(result)


def _draft(raw: bytes, brief: Brief, scope: Context) -> str:
    text = scope.answer(raw, _DRAFT_LIMIT)
    if (not brief.facts or not brief.assets or scope.missing) and not placeholders(text):
        text += "\n【待补充：本章有效材料】"
    if len(text) > _DRAFT_LIMIT:
        raise BusinessError(Code.BAD)
    return text


@dataclass(frozen=True, slots=True)
class AuthorSkills:
    _calls: Calls
    _points: tuple[Point, ...] = field(default=(), repr=False)
    _names: Names = field(default=Names(), repr=False)

    def plan(self, roots: tuple[Root, ...], scores: tuple[Score, ...]) -> tuple[Proposal, ...]:
        """以匿名章节和评分映射生成候选大纲，输入、绑定或网关异常抛业务错误。"""
        OfflineAuthor().plan(roots, scores)
        _aliases(tuple(r.ref for r in roots))
        for score in scores:
            _aliases((score.ref, *score.assets))
        # 领域对象今后即使增加内部字段也不能改变出站结构。
        scope = context(
            self._points,
            {
                "title": tuple(r.ref for r in roots),
                "requirement": tuple(s.ref for s in scores),
            },
            names=self._names,
        )
        facts = scope.extend(
            {
                "roots": [{"ref": r.ref, "category": r.category} for r in roots],
                "scores": [
                    {"ref": s.ref, "category": s.category, "assets": s.assets} for s in scores
                ],
            }
        )
        prompt = _PLAN_PROMPT + "结合title与requirement的要点拟定具体标题，来源缺失时不编造。"
        return self._calls.run(_PLAN, prompt, facts, lambda raw: _outline(raw, roots, scores))

    def draft(self, brief: Brief) -> str:
        """按单章主题生成文字候选，缺依据留占位，非法输入、输出或网关失败抛业务错误。"""
        OfflineAuthor().draft(brief)
        _aliases(brief.scores + brief.assets)
        scope = context(
            self._points,
            {
                "title": ("r1",),
                "requirement": brief.scores,
                "evidence": brief.assets,
                "parameter": ("t1", "t2", "t3") if brief.category == "technical" else (),
            },
            names=self._names,
            quote=True,
        )
        scope.parameters(brief.facts)
        facts = scope.extend(
            {
                "category": brief.category,
                "scores": brief.scores,
                "assets": brief.assets,
                "facts": brief.facts,
                "history": brief.history,
            }
        )
        return self._calls.run(
            _DRAFT, _DRAFT_PROMPT + POINT_PROMPT, facts, lambda raw: _draft(raw, brief, scope)
        )

    def scan(self, issues: tuple[Issue, ...]) -> tuple[str, ...]:
        """输入本地缺失或冲突的临时位置，返回同序提示。越界、错位或网关失败抛业务错误。"""
        OfflineAuthor().scan(issues)
        if not issues:
            return ()
        positions = tuple(i.location for i in issues)
        _aliases(positions)
        if len(set(positions)) != len(issues):
            raise BusinessError(Code.BAD)
        facts = {"issues": [{"kind": i.kind, "location": i.location} for i in issues]}
        return self._calls.run(_SCAN, _SCAN_PROMPT, facts, lambda raw: _hints(raw, issues))
