# 只以本轮不透明代号传递评分和证据。技能的二三级建议须重新校验归属与映射。
# 现存正文和手工目录优先，不将未找到父章的评分点静默移挂。
import re
from dataclasses import dataclass, replace
from hashlib import sha256

from apps.api.domain.authoring import Book, Node, Proposal, Root, Score, Section
from apps.api.domain.coverage import MAX_NODES
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.grounding import unsupported, without_numbering
from apps.api.domain.matches import Evidence, Matching
from apps.api.domain.tenders import Tender

_CATEGORIES = (
    ("pricing", "报价|价格|限价|投标函|零整比"),
    ("qualification", "资质|资格|业绩|证书|财务"),
    ("service", "售后|实施|服务|培训|运维|质保"),
    ("technical", "技术|设备|性能|参数|材质|算法|接口|软件|功率|抗风|兼容"),
    ("business", "商务|支付|交付|偏差|偏离"),
)
_TITLE = re.compile(
    r"""(?:[一-鿿 （）、：，；。！？()·—–•…/.,"'?!;:《》「」『』〈〉“”‘’【】\-]|"""
    r"CA|PDF|DOCX|OCR|ISO|IEC|GB|API|IT|AI|XML|USB|URL|Diff)+",
    re.IGNORECASE | re.ASCII,
)


@dataclass(frozen=True)
class Mapping:
    roots: tuple[Root, ...]
    scores: tuple[Score, ...]
    parents: dict[str, str]
    anchors: dict[str, str]
    assets: dict[str, Evidence]


def category(text: str) -> str:
    """从本机标题返回固定分类枚举，不传递原文。"""
    for name, pattern in _CATEGORIES:
        if re.search(pattern, text):
            return name
    return "general"


def mapping(book: Book, tender: Tender, matched: Matching, assets: tuple[Evidence, ...]) -> Mapping:
    """按当前未覆盖项和同锚点材料构造本轮映射。无有效匹配材料时给空集合。"""
    isolated = {row.id for row in tender.clauses if row.isolated}
    top = tuple(n for n in book.nodes if not n.parent and n.anchor not in isolated)
    roots = tuple(Root(f"r{i}", category(n.title)) for i, n in enumerate(top, 1))
    parents = {root.ref: n.id for root, n in zip(roots, top, strict=True)}
    mapped = {s for node in book.nodes for s in node.scores}
    assigned = {f.anchor_id: f.evidence for f in matched.findings if f.risk == "green"}
    allowed = {f"a{i}": ref for i, ref in enumerate(assets, 1)}
    scores: list[Score] = []
    anchors: dict[str, str] = {}
    for clause in tender.clauses:
        if (
            clause.isolated
            or clause.table != "scoring"
            or clause.id in mapped
            or clause.id in anchors.values()
        ):
            continue
        key = f"s{len(scores) + 1}"
        anchors[key] = clause.id
        references = tuple(a for a, e in allowed.items() if e in assigned.get(clause.id, ()))
        scores.append(Score(key, category(clause.text), references))
    return Mapping(roots, tuple(scores), parents, anchors, allowed)


def _valid(item: Proposal, known: dict[str, str]) -> None:
    if (
        type(item) is not Proposal
        or type(item.ref) is not str
        or not re.fullmatch("n[1-9][0-9]*", item.ref)
    ):
        raise BusinessError(Code.BAD)
    if item.ref in known or type(item.parent) is not str or item.parent not in known:
        raise BusinessError(Code.BAD)
    if (
        type(item.title) is not str
        or not 1 <= len(item.title) <= 60
        or not re.search("[一-鿿]", item.title)
        or not _TITLE.fullmatch(without_numbering(item.title))
        or unsupported(without_numbering(item.title))
    ):
        raise BusinessError(Code.BAD)
    for values in (item.scores, item.assets):
        if (
            type(values) is not tuple
            or any(type(x) is not str for x in values)
            or len(set(values)) != len(values)
        ):
            raise BusinessError(Code.BAD)


def _root_for(roots: tuple[Root, ...], target: str) -> set[str]:
    same = {r.ref for r in roots if r.category == target}
    return same or {r.ref for r in roots if r.category == "general"}


def _node(item: Proposal, root: str, parent: str, binding: Mapping, seen: set[str]) -> Node:
    sources = {s.ref: s for s in binding.scores}
    if not item.scores and item.assets:
        raise BusinessError(Code.BAD)
    for ref in item.scores:
        if ref not in sources or ref in seen:
            raise BusinessError(Code.BAD)
        score = sources[ref]
        if root not in _root_for(binding.roots, score.category) or not set(item.assets) <= set(
            score.assets
        ):
            raise BusinessError(Code.BAD)
        seen.add(ref)
    ids = tuple(binding.anchors[ref] for ref in item.scores)
    assets = tuple(binding.assets[ref] for ref in item.assets)
    token = sha256(repr((parent, item.title, ids)).encode()).hexdigest()[:32]
    return Node("n-" + token, parent, item.title, ids, assets)


def _children(binding: Mapping, items: tuple[Proposal, ...]) -> dict[str, list[Node]]:
    known = dict(binding.parents)
    seen: set[str] = set()
    roots: dict[str, str] = {}
    groups: dict[str, list[Node]] = {}
    for item in items:
        _valid(item, known)
        if item.parent in binding.parents:
            roots[item.ref] = item.parent
        elif item.parent not in roots:
            raise BusinessError(Code.BAD)
        root = roots.get(item.parent, item.parent)
        parent = known[item.parent]
        node = _node(item, root, parent, binding, seen)
        known[item.ref] = node.id
        groups.setdefault(parent, []).append(node)
    return groups


def combine(book: Book, binding: Mapping, items: tuple[Proposal, ...]) -> Book:
    """向保留快照插入候选子节点。重复、越权、混用材料或越层拒绝，未覆盖项仍为空。"""
    if type(items) is not tuple or len(items) + len(book.nodes) > MAX_NODES:
        raise BusinessError(Code.BAD)
    groups = _children(binding, items)
    old = {s.id: s for s in book.sections}
    result = []
    for node in book.nodes:
        result.append(node)
        for new in groups.get(node.id, []):
            if new.id in old:
                raise BusinessError(Code.BAD)
            result.append(new)
            result.extend(groups.get(new.id, []))
    if len(result) != len(book.nodes) + len(items) or len({n.id for n in result}) != len(result):
        raise BusinessError(Code.BAD)
    return replace(
        book, nodes=tuple(result), sections=tuple(old.get(n.id, Section(n.id)) for n in result)
    )
