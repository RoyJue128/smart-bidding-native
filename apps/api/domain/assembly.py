# 从确认后的章、表和招标要求生成排版基线，禁止把候选草稿当作正文。
# 只做换行归一与结构化拆分，实际排版、存储、权限均由外层负责。
import re
from decimal import Decimal

from apps.api.domain.authoring import Book
from apps.api.domain.coverage import TABLES
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import LayoutConfig, Segment
from apps.api.domain.tenders import Tender
from apps.api.domain.workflow import Stage, States, after_change, authorize, reopen, start

_INITIAL = LayoutConfig("2.20", "宋体", "1.25", True)
_FONTS = ("宋体", "仿宋", "黑体")
_REQUIRED = re.compile(
    r"正文(?:的)?(?:中文)?(?:字体|文字)?(?:应当|必须|务必|须|需|应|一律|统一)?"
    r"(?:使用|采用|选用|设置为|设为|用|为|[：:])(?:小?[一二三四五六七八\d.]+号?)?"
    r"(仿宋(?:_GB2312)?|宋体|黑体|楷体(?:_GB2312)?|微软雅黑|等线|华文仿宋|华文中宋|方正小标宋)(?!或|、)"
)


def initial() -> LayoutConfig:
    """返回未开始排版时的可编辑参数。"""
    return _INITIAL


def adjustment(config: LayoutConfig) -> LayoutConfig | None:
    """按 A4 规则给出边距、行距及签章框建议。相同则无建议。"""
    better = LayoutConfig(font_label=config.font_label)
    return better if config != better else None


def styles(config: LayoutConfig) -> None:
    """校验版式参数。合法无返回，非列表值或非定点格式抛 BAD。"""
    if not (
        re.fullmatch(r"[1-5]\.[0-9]{2}", config.margin_top)
        and Decimal(config.margin_top) <= Decimal("5.00")
        and config.font_label in _FONTS
        and config.line_height in ("1.25", "1.5", "1.75")
        and type(config.show_seal_box) is bool
    ):
        raise BusinessError(Code.BAD)


def required_fonts(tender: Tender) -> tuple[str, ...]:
    """从当前包及公共已确认条款按顺序提取正文硬性字体约束。"""
    matches = []
    for clause in tender.clauses:
        if not clause.confirmed or clause.line.package not in ("", tender.package):
            continue
        compact = re.sub(r"\s+", "", clause.text)
        for sentence in re.split(r"[，。；;,]", compact):
            if re.search("建议|推荐|可选|宜用|例如|允许|不限|不得|禁止", sentence):
                continue
            matches.extend(_REQUIRED.findall(sentence))
    return tuple(dict.fromkeys(matches))


def normalize(value: str) -> str:
    """仅统一换行表示，返回保留原空白和标点的文本。"""
    return value.replace("\r\n", "\n").replace("\r", "\n")


def segments(book: Book) -> tuple[Segment, ...]:
    """将已确认的书稿拆为稳定位置序列，套打表在前。缺章或未确认拒绝。"""
    if not book.nodes or len(book.nodes) != len(book.sections):
        raise BusinessError(Code.LAYOUT)
    rows = []
    pairs = zip(book.nodes, book.sections, strict=True)
    for node, section in sorted(pairs, key=lambda pair: pair[0].mode != "template"):
        if node.id != section.id or not section.confirmed or not section.human.strip():
            raise BusinessError(Code.LAYOUT)
        rows.append(Segment(node.id, "heading", 0, 0, normalize(node.title)))
        for i, line in enumerate(normalize(section.human).split("\n"), 1):
            if node.mode in TABLES:
                rows.extend(
                    Segment(node.id, "cell", i, j, text)
                    for j, text in enumerate(line.split("｜"), 1)
                )
            else:
                rows.append(Segment(node.id, "paragraph", i, 0, line))
    return tuple(rows)


def layout_states(states: States, changed: bool) -> States:
    """返回本次人工排版的阶段状态。确认后真实变更使终审待复核，不允许越级。"""
    authorize(states, 5)
    if states[4] in (Stage.OPEN, Stage.REVIEW):
        return start(states, 5, human=True)
    if states[4] is Stage.CONFIRMED and not changed:
        raise BusinessError(Code.LAYOUT)
    return after_change(states, 5, reopen(states, 5), changed=changed)
