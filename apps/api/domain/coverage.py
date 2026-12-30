# 依据本次选包的法定骨架核对先序树、评分覆盖和材料权限。
# 不做模型推断，空评分源不能被当成已覆盖。
import re
from dataclasses import dataclass, replace
from decimal import ROUND_DOWN, Decimal

from apps.api.domain.authoring import Node
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Evidence
from apps.api.domain.tenders import Clause, Tender
from apps.api.domain.versions import CONTROL

MAX_NODES = 1000
MAX_TITLE = 200
NEW_ID = re.compile("u-[0-9a-f]{32}")
TABLES = {
    "opening": "开标一览表",
    "details": "分项报价表",
    "business": "商务偏离表",
    "technical": "技术偏离表",
    "key": "关键商务和技术指标响应偏差表",
}
_SECTION = re.compile(r"^(?:\d+[.、]\s*)?[一二三四五六七八九十百]+、")
_SIX = re.compile(r"^第(?:六|6)章")


@dataclass(frozen=True)
class Coverage:
    total: int
    covered: int
    percent: str
    missing: tuple[str, ...]
    mandatoryMissing: tuple[str, ...]
    emptyTitles: tuple[str, ...]
    ready: bool


def coverage(nodes: tuple[Node, ...], fixed: tuple[Node, ...], scores: tuple[str, ...]) -> Coverage:
    """输入当前目录与应答集合，返回去重覆盖率及可定位的阻断项。空集合不可通过。"""
    expected = tuple(dict.fromkeys(scores))
    mapped = {score for n in nodes for score in n.scores}
    missing = tuple(s for s in expected if s not in mapped)
    actual = {n.id for n in nodes}
    absent = tuple(n.id for n in fixed if n.mandatory and n.id not in actual)
    blank = tuple(n.id for n in nodes if not n.title.strip())
    count = len(expected) - len(missing)
    pct = Decimal(count) * 100 / max(1, len(expected))
    ready = bool(expected and fixed and not (missing or absent or blank))
    return Coverage(
        len(expected),
        count,
        str(pct.quantize(Decimal("0.01"), rounding=ROUND_DOWN)),
        missing,
        absent,
        blank,
        ready,
    )


def _mode(title: str, fields: tuple[str, ...]) -> str:
    if "关键" in title and ("偏" in title or "响应" in title):
        return "key"
    for mode, pattern in (
        ("opening", "开标一览|报价汇总"),
        ("details", "分项报价"),
        ("business", "^商务(?:条款|响应)*偏[差离]"),
        ("technical", "^技术(?:条款|响应)*偏[差离]"),
    ):
        if re.search(pattern, title):
            return mode
    return "template" if fields or re.search("投标函|承诺书|授权书", title) else "text"


def _legal(clause: Clause, parent: str) -> Node:
    line = clause.line
    title = line.template
    if clause.text != line.text:
        title = _SECTION.sub("", clause.text.strip()).strip()
    if not title or len(title) > MAX_TITLE or CONTROL.search(title):
        raise BusinessError(Code.AUTHORING)
    return Node(
        "r-" + clause.id,
        parent,
        title,
        anchor=clause.id,
        mode=_mode(title, line.fields),
        mandatory=True,
    )


def skeleton(tender: Tender) -> tuple[Node, ...]:
    """由当前第六章已确认格式与法定次序生成锁定节点，缺失时返回空元组。"""
    formats = [c for c in tender.clauses if _SIX.match(c.line.chapter) and c.line.template]
    if not formats:
        return ()
    numbered = any(_SECTION.match(c.text.strip().replace("**", "")) for c in formats)
    roots: list[Node] = []
    children: dict[str, list[Node]] = {}
    for item in formats:
        if not numbered or _SECTION.match(item.text.strip().replace("**", "")):
            roots.append(_legal(item, ""))
        elif roots:
            children.setdefault(roots[-1].id, []).append(_legal(item, roots[-1].id))
    _supply_tables(roots, children)
    return tuple(n for root in roots for n in (root, *children.get(root.id, [])))


def _supply_tables(roots: list[Node], children: dict[str, list[Node]]) -> None:
    present = {n.mode for n in roots} | {n.mode for group in children.values() for n in group}
    for mode, title in TABLES.items():
        if mode in present:
            continue
        if mode == "key" and not any("偏" in n.title for n in roots):
            continue
        pattern = "投标函|报价" if mode in ("opening", "details") else "偏离|偏差"
        parent = next((n for n in roots if re.search(pattern, n.title)), roots[0])
        node = Node("t-" + mode, parent.id, title, anchor=parent.anchor, mode=mode, mandatory=True)
        children.setdefault(parent.id, []).append(node)


def _tree(nodes: tuple[Node, ...]) -> None:
    path: list[str] = []
    seen: set[str] = set()
    for n in nodes:
        if n.id in seen or not n.id or (n.parent and n.parent not in path):
            raise BusinessError(Code.BAD)
        path = path[: path.index(n.parent) + 1] if n.parent else []
        path.append(n.id)
        if len(path) > 3 or len(n.title) > MAX_TITLE or CONTROL.search(n.title):
            raise BusinessError(Code.BAD)
        seen.add(n.id)


def _check_node(node: Node, known: set[str], scores: set[str], assets: set[Evidence]) -> None:
    if node.id not in known and not NEW_ID.fullmatch(node.id):
        raise BusinessError(Code.BAD)
    if not node.mandatory and (not node.parent or node.anchor or node.mode != "text"):
        raise BusinessError(Code.BAD)
    if len(set(node.scores)) != len(node.scores) or not set(node.scores) <= scores:
        raise BusinessError(Code.BAD)
    if len(set(node.assets)) != len(node.assets) or not set(node.assets) <= assets:
        raise BusinessError(Code.DENIED)


def validate(
    before: tuple[Node, ...],
    nodes: tuple[Node, ...],
    fixed: tuple[Node, ...],
    scores: tuple[str, ...],
    assets: tuple[Evidence, ...],
    confirmed: bool,
) -> None:
    """验证整树变更，无返回。伪造结构、越权映射或未确认删除抛 BAD/DENIED。"""
    if not fixed or not nodes or len(nodes) > MAX_NODES:
        raise BusinessError(Code.BAD)
    _tree(nodes)
    rigid = tuple(replace(n, scores=(), assets=()) for n in nodes if n.mandatory)
    if rigid != fixed:
        raise BusinessError(Code.BAD)
    known = {n.id for n in (*before, *fixed)}
    if not confirmed and known - {n.id for n in nodes}:
        raise BusinessError(Code.BAD)
    expected = set(scores)
    permitted = set(assets)
    for node in nodes:
        _check_node(node, known, expected, permitted)
