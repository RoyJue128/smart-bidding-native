# 在本机已授权的当前标包内选取最少的业务线索，并重建临时引用。
# 不取项目身份、报价行、历史正文或处置理由；短线索仍属内部数据，客户端须独立重建出站白名单。
import re

from apps.api.domain.authoring import Book, Node
from apps.api.domain.clauses import LOCAL_NOTICE
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry
from apps.api.domain.matches import Evidence, Finding, Matching, Material, Parameter
from apps.api.domain.online import Point
from apps.api.domain.planning import Mapping, category
from apps.api.domain.scoring import check_material, supports
from apps.api.domain.tenders import Clause, Tender

_TOPICS = re.compile(
    r"报价|价格|限价|零整比|保证金|有效期|期限|交付|试运行|质保|售后|培训|验收|履约|工期|投标截止|开标"
    r"|评分|分值|技术|参数|功率|抗风|风速|材质|兼容|证书|证照|资质|资格|业绩|合同|废标|否决|偏离"
    r"|分包|转包|联合体|巡检|到场时间|恢复时间|修复时间|响应时限|故障|现场|应急|交货|服务期"
    r"|测试报告|检测报告|复印件|原件|缺口|签署|外壳|带宽|电压|试验|供货|施工|交货期"
    r"|付款|商务|供货|清单|范本|格式|排版|目录|签章|盖章|附件|服务|运维|响应时间|安全|实施"
)
_PRIORITY = ("redlines", "qualification", "scoring", "supply", "templates", "redlines")
_MAX_POINT = 4000
_TECH = {"POWER": "powerW", "WIND": "windMs", "SHELL": "shell"}
_PURPOSE = {
    "certificate": "电磁兼容证书",
    "contract": "同类业绩合同",
    "catalog": "数据库目录",
    "screenshot": "公告截图",
    "commitment": "信创承诺书",
    "compatLetter": "兼容服务承诺书",
    "compatProof": "兼容测试证明",
}


def _short(text: str) -> str:
    # Point 到本机适配器为止。先完整识别再由客户端按句脱敏，禁止在服务层切断限定条件。
    if len(text) > _MAX_POINT or LOCAL_NOTICE in text:
        return "依据待核"
    return text.strip() or "依据待核"


def _eligible(row: Clause) -> bool:
    return not row.isolated and len(row.text) <= _MAX_POINT and LOCAL_NOTICE not in row.text


def _requirement(ref: str, row: Clause) -> tuple[Point, ...]:
    if not _eligible(row):
        return ()
    return (Point(ref, "requirement", _short(row.text)),)


def _confirmed(tender: Tender, identifier: str) -> Clause:
    matches = [row for row in tender.clauses if row.id == identifier]
    if len(matches) != 1 or not matches[0].confirmed:
        raise BusinessError(Code.STALE)
    row = matches[0]
    if not tender.package or row.line.package not in ("", tender.package):
        raise BusinessError(Code.DENIED)
    return row


def related(rows: list[Clause], question: str, stage: int) -> tuple[Clause, ...]:
    """从可定位条款按业务主题、当前阶段和风险挑选至多三条。指定主题无依据时留空。"""
    topics = set(_TOPICS.findall(question))
    ranked = []
    for row in rows:
        if not _eligible(row):
            continue
        matches = len(topics.intersection(_TOPICS.findall(row.text)))
        if topics and not matches:
            continue
        priority = (matches, row.table == _PRIORITY[stage - 1], row.critical, not row.confirmed)
        ranked.append((priority, row))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return tuple(row for _, row in ranked[:3])


def questions(rows: tuple[Clause, ...]) -> tuple[Point, ...]:
    """按已核对的预览来源顺序生成问答线索，不向模型交付真实锚点。"""
    return tuple(p for i, row in enumerate(rows, 1) for p in _requirement(f"s{i}", row))


def _parameter(ref: str, param: Parameter) -> Point:
    label, unit = {"powerW": ("功率", "W"), "windMs": ("抗风", "m/s"), "shell": ("外壳材质", "")}[
        param.key
    ]
    return Point(ref, "parameter", _short(f"{label}：{param.value}{unit}"))


def gap(tender: Tender, state: Matching, item: Finding) -> tuple[Point, ...]:
    """仅传本条缺口的触发依据和同项技术参数，无真实依据时不虚构。旧版或错包拒绝。"""
    if item.risk == "green":
        return ()
    result: list[Point] = []
    if item.anchor_id:
        source = _confirmed(tender, item.anchor_id)
        if not _eligible(source):
            return ()
        result.extend(_requirement("s1", source))
    for param in state.offer.parameters:
        if param.key == _TECH.get(item.rule):
            result.append(_parameter("t1", param))
    return tuple(result)


def plan(book: Book, tender: Tender, binding: Mapping) -> tuple[Point, ...]:
    """按本次根节点和未覆盖评分映射返回标题与要求。旧条款或未确认引用拒绝。"""
    excluded = {row.id for row in tender.clauses if row.isolated}
    names = {node.id: node.title for node in book.nodes if node.anchor not in excluded}
    result = [
        Point(ref, "title", _short(names[key]))
        for ref, key in binding.parents.items()
        if key in names
    ]
    for ref, key in binding.anchors.items():
        result.extend(_requirement(ref, _confirmed(tender, key)))
    return tuple(result)


def _evidence(item: Material, ref: Evidence, entry: Entry) -> str:
    check_material(item, entry)
    page = {f.name: f.value.strip() for f in entry.fields if f.page == ref.page and f.value.strip()}
    if not page or not 1 <= ref.page <= entry.pages:
        raise BusinessError(Code.STALE)
    if item.purpose == "contract":
        return f"同类业绩合同 {item.voltage_kv}kV"
    if not supports(item, entry):
        return "依据待核"
    # 只采信绑定页已核字段中明确标示的报告，不从材料用途或标题反推报告类型。
    if item.purpose == "compatProof":
        for key in ("parameters", "summary", "name"):
            if re.fullmatch(r"(?:系统)?兼容(?:性)?(?:检测|测试)报告", page.get(key, "")):
                return page[key]
    return _PURPOSE[item.purpose]


def chapter(
    node: Node, tender: Tender, state: Matching, entries: dict[int, Entry] | None = None
) -> tuple[Point, ...]:
    """从当前文字章绑定的已核材料和评分点取依据。旧材料、跨包或历史替代拒绝。"""
    if (state.project, state.revision, state.package, state.status) != (
        tender.project,
        tender.revision,
        tender.package,
        "confirmed",
    ):
        raise BusinessError(Code.STALE)
    result: list[Point] = []
    if not any(row.isolated and node.anchor == row.id for row in tender.clauses):
        result.append(Point("r1", "title", _short(node.title)))
    for i, key in enumerate(node.scores, 1):
        result.extend(_requirement(f"s{i}", _confirmed(tender, key)))
    for i, ref in enumerate(node.assets, 1):
        matches = [m for m in state.materials if (m.id, m.revision) == (ref.id, ref.revision)]
        if ref.kind != "asset" or len(matches) != 1 or not entries or ref.id not in entries:
            raise BusinessError(Code.STALE)
        result.append(Point(f"a{i}", "evidence", _evidence(matches[0], ref, entries[ref.id])))
    if category(node.title) == "technical":
        for i, param in enumerate(state.offer.parameters, 1):
            result.append(_parameter(f"t{i}", param))
    return tuple(result)
