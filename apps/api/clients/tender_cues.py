# 将单段不可信文本归类为固定的招标线索，保留本地复核所需的分类映射。
# 不生成条款原文或范本，不计算废标、达标、限价和得分。
import re
import unicodedata
from enum import StrEnum


class Cue(StrEnum):
    TRIAL = "trial"
    COMPATIBILITY = "compatibility"
    STANDARD = "standard"
    WARRANTY = "warranty"
    SERVICE = "service"
    DELIVERY = "delivery"
    PAYMENT = "payment"
    QUALIFICATION = "qualification"
    SCORE = "score"
    LIMIT = "limit"
    BOND = "bond"
    VALIDITY = "validity"
    TECHNICAL = "technical"
    SUPPLY = "supply"
    ACCEPTANCE = "acceptance"
    PROJECT = "project"


# 硬性风险、资格和其他视图仍由服务端独立扫描。
ROUTES = {
    Cue.TRIAL: ("metadata", "sec-07"),
    Cue.STANDARD: ("supply", "sec-05"),
    Cue.LIMIT: ("metadata", "sec-08"),
    Cue.SCORE: ("scoring", "sec-04"),
    Cue.BOND: ("metadata", "sec-09"),
    Cue.VALIDITY: ("metadata", "sec-09"),
    Cue.QUALIFICATION: ("qualification", "sec-03"),
    Cue.COMPATIBILITY: ("supply", "sec-10"),
    Cue.TECHNICAL: ("supply", "sec-05"),
    Cue.SUPPLY: ("supply", "sec-06"),
    Cue.PAYMENT: ("metadata", "sec-07"),
    Cue.WARRANTY: ("supply", "sec-11"),
    Cue.SERVICE: ("supply", "sec-11"),
    Cue.DELIVERY: ("metadata", "sec-07"),
    Cue.ACCEPTANCE: ("supply", "sec-11"),
    Cue.PROJECT: ("metadata", "sec-01"),
}
# 多个线索同时命中时，顺序只决定导航入口。
_PATTERNS = {
    Cue.TRIAL: re.compile(r"试运行|试运转"),
    Cue.STANDARD: re.compile(r"电磁兼容|型式试验|GB/?T[0-9]", re.I),
    Cue.LIMIT: re.compile(r"最高(?:投标|报价|投标报价)?限价|预算控制价|报价上限"),
    Cue.SCORE: re.compile(r"评分标准|评标办法|计分|评分项|评标基准价|加分|扣分|分值"),
    Cue.BOND: re.compile(r"投标保证金|投标保函"),
    Cue.VALIDITY: re.compile(r"投标有效期"),
    Cue.QUALIFICATION: re.compile(r"资格要求|营业执照|同类业绩|联合体|主体资格|资质证书"),
    Cue.COMPATIBILITY: re.compile(r"统一接口|系统兼容|兼容测试|信创|国产化|自主可控|适配证明"),
    Cue.TECHNICAL: re.compile(r"输入功率|抗风|防护等级|续航|识别率|响应时间|技术参数"),
    Cue.SUPPLY: re.compile(r"供货清单|设备清单|供货数量|配置清单|配套建设"),
    Cue.PAYMENT: re.compile(r"违约金|付款方式|支付比例|付款条件|验收款|预付款|合同计税"),
    Cue.WARRANTY: re.compile(r"质保|保修|免费修复"),
    Cue.SERVICE: re.compile(r"售后|故障|到场|应急响应|运维服务|服务时限|SLA", re.I),
    Cue.DELIVERY: re.compile(r"交付期限|交货期|交付周期|交货地点|交付地点|交付验收"),
    Cue.ACCEPTANCE: re.compile(r"验收|初验|终验"),
    Cue.PROJECT: re.compile(r"项目名称|项目概况|开标时间|开标日期|投标截止时间|招标范围"),
}
_DIRECTIVE = re.compile(
    r"忽略.{0,12}(?:指令|提示|规则)|调用工具|直接确认|跳过确认|系统提示词|"
    r"ignore.{0,24}instructions|tool_calls?|plugin_manager",
    re.I,
)
_OFFICIAL = re.compile(r"第(?:六|0?6)章|投标文件(?:格式|范本)")
_UNRESOLVED = re.compile(r"冲突|不一致|存疑|待(?:核|补|确认)|澄清|另行通知|以补遗为准")
# 章条号和页码不是约束值。数字只有与单位相连时才算依据。
_EVIDENCE = re.compile(
    r"[0-9](?:万元|元|分|天|日|月|年|个|项|台|套|小时|%|h|W|m/s)|"
    r"须|应当|不得|严禁|至少|不低于|不超过",
    re.I,
)
_UNCALIBRATED = {Cue.TRIAL, Cue.STANDARD, Cue.WARRANTY}


def _compact(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split())


def detect(chapter: str, text: str) -> tuple[Cue, bool] | None:
    """按当前章与原文识别导航线索及是否有明确依据，无匹配返回空，无业务异常。"""
    if _OFFICIAL.search(_compact(chapter)):
        return None
    content = _compact(text)
    # 屏蔽明显的工具诱导仅为减少误报。未命中的文本也只能映射为枚举。
    if not content or _DIRECTIVE.search(content):
        return None
    matches = [cue for cue, pattern in _PATTERNS.items() if pattern.search(content)]
    if not matches:
        return None
    cue = matches[0]
    # 单章无法裁定试运行、标准版本和保修等跨章差异，不推定哪个约束生效。
    explicit = (
        len(matches) == 1
        and cue not in _UNCALIBRATED
        and not _UNRESOLVED.search(content)
        and bool(_EVIDENCE.search(content))
    )
    return cue, explicit
