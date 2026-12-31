# 用当前调用的匿名代号生成大纲候选、单章文字草稿和有序核对提示。
# 不接收原文或数值，不执行检索、授权、版本写入、表格渲染或人工确认。
import re
from dataclasses import dataclass

from apps.api.domain.authoring import Brief, Issue, Proposal, Root, Score
from apps.api.domain.errors import BusinessError, Code


@dataclass(frozen=True)
class _Topic:
    title: str
    summary: str
    detail: str
    slot: str


_TOPICS = {
    "general": _Topic(
        "综合响应",
        "本章按招标范围梳理工作内容、交付边界和核对依据。",
        "各项工作按实施条件、处理过程和交付成果展开，分别列明与相关条款的对应关系。",
        "工作范围与交付依据",
    ),
    "technical": _Topic(
        "技术响应",
        "技术方案从使用场景出发，说明设备组成、接口关系和验证方法。",
        "设备选型与现场条件逐项对照，接口部分区分数据来源、传输方向和异常处理方式。",
        "设备选型与技术验证依据",
    ),
    "business": _Topic(
        "商务响应",
        "本章按商务条款说明供货范围、交付条件与双方配合事项。",
        "交接环节分别列明所需文件、核对方式和记录要求，便于追溯各项交付内容。",
        "交付条件及对应商务依据",
    ),
    "qualification": _Topic(
        "资格证明",
        "资格说明按主体资格、业务范围和相关经历归类。",
        "证明材料依次说明适用主体、覆盖范围及有效期间，供逐项比对资格要求。",
        "资格条件对应的证明材料",
    ),
    "pricing": _Topic(
        "报价说明",
        "本章说明计价范围及费用归属，具体报价以本项目报价表为准。",
        "各项费用按供货清单对应列示，区分设备、配套服务与附带工作的计价边界。",
        "计价范围和费用归属依据",
    ),
    "service": _Topic(
        "实施与服务",
        "服务方案按现场准备、安装调试、操作培训与运行支持组织。",
        "现场问题按受理、定位、处理和复核记录，交接资料包括问题描述与处理记录。",
        "服务范围与实施安排",
    ),
}


@dataclass(frozen=True)
class _Fact:
    description: str
    slot: str


# 事实代号只有主题，没有原始值。禁止从字段存在推断产品达标或材料齐全。
_FACTS = {
    "powerW": _Fact(
        "最大输入功率以同型号设备的测试记录为核对依据，区分工作状态和测试条件。",
        "最大输入功率测试记录",
    ),
    "windMs": _Fact(
        "抗风能力按作业场景说明，核对测试环境与实际作业条件的差异。",
        "作业抗风能力检测依据",
    ),
    "shell": _Fact(
        "外壳材质按部件位置分别说明，并与对应型号的材料规格书核对。",
        "外壳材质规格书",
    ),
    "certificate": _Fact("证书按签发主体、适用范围及有效期间逐项对应。", "有效证书及适用范围"),
    "contract": _Fact(
        "合同业绩按签署时间和供货范围归类，关联盖章页与对应清单。",
        "合同签署页和供货清单",
    ),
    "commitment": _Fact(
        "书面响应按规定格式列明适用对象、事项范围及签署要求。",
        "规定格式的书面响应材料",
    ),
    "catalog": _Fact("目录条目按发布机构和产品版本与拟投产品对应。", "适用产品目录条目"),
    "screenshot": _Fact("截图随对应条目列示，保留发布来源以供核查。", "目录截图与发布来源"),
    "compatLetter": _Fact(
        "兼容服务的书面说明区分对接范围、双方职责和验证方式。",
        "兼容服务书面说明",
    ),
    "compatProof": _Fact(
        "兼容性测试依据按系统版本、接口场景及测试记录组织。",
        "兼容测试证明",
    ),
}
_HINTS = {
    "missing": "待核。请对照当前条款和有效材料补充标记位置的缺项，再复核正文。",
    "conflict": "待核。此处存在口径冲突，请对照相关章节、原文和生效补遗后人工确定。",
}
_HISTORY = ("h1", "h2", "h3")
_INDEX = re.compile(r"[1-9][0-9]*")


def _ref(value: str, prefix: str) -> None:
    if type(value) is not str or not value.startswith(prefix) or not _INDEX.fullmatch(value[1:]):
        raise BusinessError(Code.BAD)


def _refs(values: tuple[str, ...], prefix: str) -> None:
    if type(values) is not tuple:
        raise BusinessError(Code.BAD)
    for value in values:
        _ref(value, prefix)


def _topic(category: str) -> _Topic:
    if type(category) is not str or category not in _TOPICS:
        raise BusinessError(Code.BAD)
    return _TOPICS[category]


def _parents(roots: tuple[Root, ...]) -> dict[str, str]:
    result: dict[str, str] = {}
    seen: set[str] = set()
    for root in roots:
        if type(root) is not Root:
            raise BusinessError(Code.BAD)
        _ref(root.ref, "r")
        _topic(root.category)
        if root.ref in seen:
            raise BusinessError(Code.BAD)
        seen.add(root.ref)
        result.setdefault(root.category, root.ref)
    return result


type _Groups = dict[tuple[str, ...], list[str]]


def _group(scores: tuple[Score, ...]) -> dict[str, _Groups]:
    groups: dict[str, _Groups] = {}
    seen: set[str] = set()
    for score in scores:
        if type(score) is not Score:
            raise BusinessError(Code.BAD)
        _ref(score.ref, "s")
        _topic(score.category)
        _refs(score.assets, "a")
        if score.ref in seen:
            raise BusinessError(Code.BAD)
        seen.add(score.ref)
        # 每个节点只能表示一组材料关系。取并集会把某项证明误绑给同类的其他评分项。
        assets = tuple(dict.fromkeys(score.assets))
        groups.setdefault(score.category, {}).setdefault(assets, []).append(score.ref)
    return groups


def _propose(output: list[Proposal], root: str, topic: _Topic, groups: _Groups) -> None:
    parent = root
    if len(groups) > 1:
        parent = f"n{len(output) + 1}"
        output.append(Proposal(parent, root, topic.title))
    for assets, scores in groups.items():
        title = topic.title
        if parent != root:
            title += "与佐证材料" if assets else "待核事项"
        output.append(Proposal(f"n{len(output) + 1}", parent, title, tuple(scores), assets))


def _validate(brief: Brief) -> _Topic:
    if type(brief) is not Brief:
        raise BusinessError(Code.BAD)
    _refs(brief.scores, "s")
    _refs(brief.assets, "a")
    if type(brief.history) is not tuple or len(brief.history) > len(_HISTORY):
        raise BusinessError(Code.BAD)
    if any(type(key) is not str or key not in _HISTORY for key in brief.history):
        raise BusinessError(Code.BAD)
    if len(set(brief.history)) != len(brief.history):
        raise BusinessError(Code.BAD)
    if type(brief.facts) is not tuple or any(
        type(key) is not str or key not in _FACTS for key in brief.facts
    ):
        raise BusinessError(Code.BAD)
    return _topic(brief.category)


class OfflineAuthor:
    def plan(self, roots: tuple[Root, ...], scores: tuple[Score, ...]) -> tuple[Proposal, ...]:
        """按法定骨架和已确认映射返回二三级候选。非法输入、重复来源抛 BAD。"""
        if type(roots) is not tuple or type(scores) is not tuple:
            raise BusinessError(Code.BAD)
        parents = _parents(roots)
        output: list[Proposal] = []
        for category, groups in _group(scores).items():
            # 没有合适父章时保留未映射项，让覆盖门禁提示人工定位。
            root = parents.get(category) or parents.get("general")
            if root:
                _propose(output, root, _TOPICS[category], groups)
        return tuple(output)

    def draft(self, brief: Brief) -> str:
        """按单章脱敏代号返回普通文字草稿，非法代号或历史参考超限抛 BAD。"""
        topic = _validate(brief)
        paragraphs = [topic.summary, topic.detail]
        if brief.scores:
            paragraphs.append("评审要点按对应条款分列，分别说明响应内容和核对依据。")
        # 历史代号不携带事实，不能据此补齐本项目证据。当前材料也只按主题展开。
        for key in dict.fromkeys(brief.facts):
            fact = _FACTS[key]
            slot = "" if brief.assets else f"【待补充：{fact.slot}】"
            paragraphs.append(fact.description + slot)
        if not brief.facts:
            paragraphs.append(f"【待补充：{topic.slot}】")
        return "\n".join(paragraphs)

    def scan(self, issues: tuple[Issue, ...]) -> tuple[str, ...]:
        """将本地检查结果逐项映射成同序提示，未知类别或非法定位抛 BAD。"""
        if type(issues) is not tuple:
            raise BusinessError(Code.BAD)
        hints = []
        for issue in issues:
            if type(issue) is not Issue or type(issue.kind) is not str or issue.kind not in _HINTS:
                raise BusinessError(Code.BAD)
            _ref(issue.location, "p")
            hints.append(_HINTS[issue.kind])
        return tuple(hints)
