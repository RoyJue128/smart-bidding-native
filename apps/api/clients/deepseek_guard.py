# 在提问和条款进入模型前筛查指令，核对统计、授权引用与输出内容。
# 脱敏业务句仅在非指令字段中发送，不执行工具、不批准业务操作。
import re
import unicodedata

from apps.api.clients.deepseek_isolation import command, compact
from apps.api.clients.deepseek_mask import masked, unsafe_reply, useful
from apps.api.clients.deepseek_names import Names
from apps.api.clients.deepseek_terms import MEASURE, ORDINAL, topics
from apps.api.clients.deepseek_wire import decode
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import QuestionContext

_MAX_QUESTION = 1000
_STATES = {"state:not_started", "state:in_progress", "state:confirmed", "state:needs_review"}
_NUMERIC = re.compile(r"0|[1-9][0-9]{0,8}")
_SOURCES = ("s1", "s2", "s3")
_INTENTS = {
    "原因": ("为何", "为什么", "原因", "不能", "失败"),
    "定位": ("哪里", "在哪", "查找", "查看"),
    "步骤": ("如何", "怎么", "步骤", "流程", "下一步"),
    "重点": ("什么", "哪些", "重点", "注意", "优先"),
    "影响": ("影响", "后果", "风险"),
    "对比": ("比较", "相比", "对比", "哪个", "优先"),
    "条件": ("可否", "能否", "是否", "必须", "需要", "多久", "期限"),
    "含义": ("意思", "含义", "解释", "区别"),
}
_PROSE = re.compile(r"""[一-鿿，。！？、；：“”‘’【】《》「」『』〈〉（） \n.,:;!?()'"%\-—–·•…/]+""")
_PERCENT_VALUE = re.compile(
    r"[0-9零〇一二两三四五六七八九十百千万亿壹贰叁肆伍陆柒捌玖拾佰仟][\W_]*%"
)
_BUSINESS = re.compile(
    r"(?<![a-z])(?:CA|PDF|DOCX|OCR|AI|USB|API|ISO|GB|IEC|IT|XML|URL|Diff)(?![a-z])", re.I
)
_REVIEW = re.compile(
    r"(?:是否|能否|能不能|尚未|无法确定|核实是否|不一定)(?:完全)?(?:满足(?:招标)?要求|符合要求|达标|已通过|已确认)"
)
_UNSUPPORTED = re.compile(
    r"已确认|已豁免|已放行|已通过|已完成|已核对|无残留|无风险|无偏离|"
    r"完全符合|符合要求|必然|允许导出|可以导出|可放行|直接导出|必须废标|无需复核|"
    r"保证(?:提供|满足|完成|按期)|我方保证|我方将|我司|满足要求|无需核对|达标|判定合格|"
    r"无负偏离|满足招标|符合招标|完全满足|我方必定|百分之|千分之|"
    r"(?<!核对)(?<!检查)(?<!提交)(?<!出具)承诺(?!书|函|文件|材料|条款|内容)|"
    r"评审通过|同意放行|可以放行|已合规|判定符合|审核通过|确认通过|自动批准|一定履行|"
    r"(?:报价|价格|金额|限价|预算)为[零〇一二两三四五六七八九十百千万亿]|"
    r"[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟]+[元圆万亿瓦套台件]|"
    r"[零〇一二三四五六七八九十幺]{5,}|(?:密钥|口令|密码|凭据)(?:如下|等于)"
)


def file_directive(text: str) -> bool:
    """输入完整文件行，识别潜在越权指令，不因正常工具或凭据术语拒绝。"""
    return command(text)


def directed(text: str) -> bool:
    """检查提问及模型回复中的指令，输入不会被解释、执行或用于访问链接。"""
    return command(text)


def _statistics(facts: tuple[str, ...]) -> None:
    if type(facts) is not tuple or len(facts) != 4 or any(type(v) is not str for v in facts):
        raise BusinessError(Code.BAD)
    if facts[0] not in _STATES:
        raise BusinessError(Code.BAD)
    totals = []
    for key, entry in zip(("clauses", "confirmed", "critical"), facts[1:], strict=True):
        name, _, count = entry.partition(":")
        if name != key or not _NUMERIC.fullmatch(count):
            raise BusinessError(Code.BAD)
        totals.append(int(count))
    if max(totals[1:]) > totals[0]:
        raise BusinessError(Code.BAD)


def question_data(
    question: str, context: QuestionContext, names: Names | None = None
) -> dict[str, object]:
    """只输出当前阶段、合规统计、授权来源与脱敏的提问。无法安全提炼时抛 BAD。"""
    if type(question) is not str or not 1 <= len(question.strip()) <= _MAX_QUESTION:
        raise BusinessError(Code.BAD)
    if type(context) is not QuestionContext or directed(question):
        raise BusinessError(Code.BAD)
    if type(context.stage) is not int or not 1 <= context.stage <= 6:
        raise BusinessError(Code.BAD)
    _statistics(context.facts)
    sources = context.sources
    if type(sources) is not tuple or any(type(ref) is not str for ref in sources):
        raise BusinessError(Code.BAD)
    if sources != _SOURCES[: len(sources)]:
        raise BusinessError(Code.BAD)
    (safe,) = masked((question,), names or Names())
    if not useful(safe) or len(safe) > _MAX_QUESTION:
        raise BusinessError(Code.BAD)
    terms = topics(safe)
    intent = [k for k, words in _INTENTS.items() if any(w in safe for w in words)]
    return {
        "stage": context.stage,
        "facts": context.facts,
        "sources": sources,
        "question": {"topics": terms, "intent": intent or ["核对"], "sentence": safe},
    }


def prose(value: object, limit: int) -> str:
    """返回有界中文纯文字，不接受控制字符、链接、工具指令或擅定数值和结论，非法抛 BAD。"""
    if type(value) is not str or not value.strip() or len(value) > limit:
        raise BusinessError(Code.BAD)
    if unsafe_reply(value) or directed(value) or MEASURE.search(value):
        raise BusinessError(Code.BAD)
    normalized = unicodedata.normalize("NFKC", value)
    if _PERCENT_VALUE.search(normalized):
        raise BusinessError(Code.BAD)
    plain = _BUSINESS.sub("术语", ORDINAL.sub("序号", normalized))
    if not _PROSE.fullmatch(plain) or not re.search("[一-鿿]", value):
        raise BusinessError(Code.BAD)
    if _UNSUPPORTED.search(_REVIEW.sub("待核", compact(plain))):
        raise BusinessError(Code.BAD)
    return value.strip()


def text_reply(raw: bytes, limit: int) -> str:
    """输入只含 text 的 JSON，返回限长建议。未知字段或不安全文本抛 BAD。"""
    body = decode(raw)
    if set(body) != {"text"}:
        raise BusinessError(Code.BAD)
    return prose(body["text"], limit)
