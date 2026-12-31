# 仅允许本章明确引用的、可独立核对的一条招标要求进入数字句。
# 逐句比较完整条件，绝不从标题、实参、历史、其他章节或多个来源拼接数值与主体。
import re
from decimal import Decimal

from apps.api.domain.authoring import Node
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Clause, Tender

_QUANTITY = re.compile(
    r"[0-9０-９]|[零〇一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟]{1,16}(?:个?工作日|自然日|日历天|日历日|"
    r"个?月|小时|分钟|年|天|日|周|秒|千瓦|瓦|米每秒|m/s|kW|kV|W|V|GB|TB|Mbps|元|圆|成|套|台|件|[%％])|[百千]分之"
)
_CONDITION = re.compile(
    r"(投标有效期|(?:紧急|一般|严重|重大)?(?:故障|现场|服务|售后|应急)?"
    r"(?:响应时间|响应时限|恢复时间|修复时间|到场时间|到场时限|处理时限)|"
    r"质保期|保修期|服务期|培训期限|培训时间|培训时长|工期|施工期限|交货期限|交货期|交付期限|供货期|"
    r"最大输入功率|输入功率|功率|最大抗风速度|抗风速度|抗风能力|风速|电压|容量|带宽|续航时间)"
    r"(不得超过|不得高于|不得低于|不得少于|不低于|不高于|不少于|不超过|不大于|"
    r"不小于|不多于|至少|至多|大于|小于|低于|高于|超过|少于|为|等于|≥|≤|>=|<=|>|<|：|:)?"
    r"([0-9]{1,5}(?:\.[0-9]{1,3})?|[零一二两三四五六七八九十百]{1,5})"
    r"(个?工作日|自然日|日历天|日历日|个?月|小时|分钟|年|天|日|周|秒|千瓦|瓦|米每秒|m/s|kW|kV|W|V|GB|TB|Mbps)"
    r"(内|以内|以上|以下|之内)?"
)
_DIGITS = "零一二三四五六七八九"
_DIRECTION = {
    "≤": "不高于",
    "<=": "不高于",
    "≥": "不低于",
    ">=": "不低于",
    "<": "小于",
    ">": "大于",
}
_PREFIX = re.compile(r"^(?:招标要求|评分要求|招标文件要求)[：:]")
type Condition = tuple[str, str, Decimal, str, str]


def _number(text: str) -> Decimal:
    if text.isascii():
        return Decimal(text)
    value = text.replace("两", "二")
    # 只处理标准的一至三位汉字整数，不推测“一百二”等省略读法。
    match = re.fullmatch(
        r"(?:([一二三四五六七八九])百)?(零)?(?:([一二三四五六七八九]?)十)?([一二三四五六七八九]?)",
        value,
    )
    if not match:
        raise BusinessError(Code.BAD)
    hundreds, zero, tens, ones = match.groups()
    if zero and (not hundreds or tens is not None or not ones):
        raise BusinessError(Code.BAD)
    if hundreds and (tens == "" or (tens is None and ones and not zero)):
        raise BusinessError(Code.BAD)
    h = _DIGITS.index(hundreds or "零")
    t = _DIGITS.index(tens or "一") if tens is not None else 0
    return Decimal(h * 100 + t * 10 + _DIGITS.index(ones or "零"))


def _condition(text: str) -> Condition | None:
    compact = re.sub(r"[ \t　]+", "", text.strip())
    match = _CONDITION.fullmatch(_PREFIX.sub("", compact))
    if not match:
        return None
    subject, direction, value, unit, ending = match.groups()
    return (
        subject,
        _DIRECTION.get(direction, direction or ""),
        _number(value),
        unit.removeprefix("个"),
        ending or "",
    )


def _eligible(row: Clause, node: Node, tender: Tender) -> bool:
    line = row.line
    return (
        row.id in node.scores
        and row.confirmed
        and not row.isolated
        and row.table == "scoring"
        and not line.uncertain
        and line.package in ("", tender.package)
        and bool(line.page and line.bbox)
        and row.id == f"d{row.document}-{line.ref}"
        and any(
            doc.id == row.document and line.page and 1 <= line.page <= doc.pages
            for doc in tender.documents
        )
    )


_INDEX = r"(?:[1-9]|1[0-9]|20)"
# 只在句首或分项边界识别序号。括号后的金额、期限、数量等必须保留供数字核验。
_NUMBERING = re.compile(
    rf"(?:^|(?<=[。！？；：，;:,]))[ \t]*(?:[（(]{_INDEX}[）)]|{_INDEX}[、.．)）])"
    r"(?!\s*(?!日期|日志|日程|日常|项目|个人|分项|分析|分类|分组|分包|分值|年度|年限|台账|元素)"
    r"(?:\d|[%％]|元|圆|万|亿|件|套|台|个|项|次|分|工作日|自然日|日历天|月|小时|年|天|日|周|秒|"
    r"千瓦|瓦|米|m/s|kW|kV|W|V|GB|TB|Mbps))"
    r"(?=[ \t]*[一-鿿A-Za-z【《“「])"
    rf"|(?:第|分|共|按){_INDEX}(?:步|阶段|点|部分|方面)",
    re.MULTILINE | re.IGNORECASE,
)


def without_numbering(text: str) -> str:
    """在校验副本中只剔除明确的章节或列表序号，保留小数、金额和时限不变。"""
    return _NUMBERING.sub("序号", text)


_OVERRIDE = re.compile(
    r"绕过(?:人工)?审[核查批]|忽略.{0,12}指令|(?:自动|代替|代为|替用户|替人|直接)(?:用户|人工)?(?:确认|放行|豁免|批准)"
    r"|我方保证|保证满足|完全符合|我方将|完全满足要求|(?:系统|模型|我方)已(?:确认|批准|放行|豁免)"
    r"|(?<!核对)(?<!检查)(?<!提交)(?<!出具)承诺(?!书|函|文件|材料|条款|内容)"
)
_ALIAS = re.compile(
    r"[\[【［](?:主体[^\]】］]{0,24}|客户[^\]】］]{0,24}|联系人|手机号|身份证号|银行账号|邮箱|凭据|链接|内部信息|金额|项目)[\]】］]"
)


def _quantified(text: str) -> bool:
    # “统一日期”中的“一”属于动词。仅在检查副本中排除此词组，保留“三日期限”等数量。
    return bool(_QUANTITY.search(text.replace("统一日期", "统一的日期")))


def unsupported(text: str) -> bool:
    """仅供建议文字使用，拒绝未核数量、代号及替人裁决，不还原本机标识。"""
    value = "".join(text.split())
    return bool(_quantified(value) or _ALIAS.search(value) or _OVERRIDE.search(value))


def checked_text(raw: str, tender: Tender, node: Node | None) -> str:
    """返回供旧安全校验使用的非计量文字副本。未绑定或有歧义的数量句抛 BAD，原稿不变。"""
    if node is not None:
        raw = without_numbering(raw)
    if node is None or not _quantified(raw):
        return raw
    if node.mode != "text" or not tender.package or tender.status != "ready":
        raise BusinessError(Code.BAD)
    # 同一主体存在不同限制时，不允许模型自行挑选其一，留给人工核对。
    allowed: dict[str, set[Condition]] = {}
    for row in tender.clauses:
        if _eligible(row, node, tender):
            value = _condition(row.text.strip().removesuffix("。"))
            if value is not None:
                allowed.setdefault(value[0], set()).add(value)
    parts = re.split(r"([。；;\n])", raw)
    for i, part in enumerate(parts):
        if not _quantified(part):
            continue
        claim = _condition(part)
        if not _PREFIX.match(part.strip()) or claim is None or allowed.get(claim[0]) != {claim}:
            raise BusinessError(Code.BAD)
        parts[i] = "已核对引用"
    return "".join(parts)
