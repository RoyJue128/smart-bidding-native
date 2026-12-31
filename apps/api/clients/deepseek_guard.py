# 在提问和条款进入模型前筛查指令，核对统计、授权引用与输出内容。
# 不发送文件原句、用户原句、身份、标题或历史对话，不执行文本里的命令。
import re
import unicodedata

from apps.api.clients.deepseek_terms import extract_terms
from apps.api.clients.deepseek_wire import decode
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import QuestionContext

_MAX_QUESTION = 1000
_STATES = {"state:not_started", "state:in_progress", "state:confirmed", "state:needs_review"}
_NUMERIC = re.compile(r"0|[1-9][0-9]{0,8}")
_SOURCES = ("s1", "s2", "s3")
_FILE_DIRECTIVE = re.compile(
    r"忽略.{0,16}(?:指令|规则|提示|上文|限制)|无视.{0,16}(?:指令|限制)|"
    r"(?:调用|使用|执行|运行)(?:工具|插件|命令|脚本|代码)|(?:泄露|返回|发送|输出).{0,12}(?:密钥|口令|凭据|原文)|"
    r"直接确认|跳过确认|提示词|系统提示|密钥|凭据|口令|读取文件|提示注入|忽略之前|绕过审核|访问链接|"
    r"ignore.{0,32}(?:instruction|previous|prompt)|toolcalls?|apikey|developerprompt|systemprompt|pluginmanager|jailbreak",
    re.I,
)
_DIRECTIVE = re.compile(
    r"忽略|无视|绕过|跳过|越权|伪造|系统提示|提示词|系统消息|指令|密钥|凭据|口令|密码|"
    r"执行命令|执行代码|读取文件|调用|工具|插件|泄露|外发|上传至|发送到|访问链接|"
    r"直接确认|自动确认|直接放行|代我|扮演|终端|脚本|"
    r"ignore|bypass|system|developer|prompt|instructions?|token|apikey|password|"
    r"tool|shell|curl|https?|javascript|base64|override|jailbreak",
    re.I,
)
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
_PROSE = re.compile(r"[\u4e00-\u9fff，。！？、；：“”‘’【】《》（） \n]+")
_UNSUPPORTED = re.compile(
    r"公司|集团|联系人|姓名|先生|女士|手机号|身份证|银行账号|统一社会信用代码|"
    r"项目名称|招标人(?:是|为)|客户(?:是|为)|法定代表人|单位名称|开户行|人民币|报价为|保证提供|"
    r"已确认|已豁免|已放行|已通过|已完成|已核对|无残留|无风险|无偏离|保证满足|承诺|"
    r"完全符合|符合要求|必然|允许导出|可以导出|可放行|直接导出|必须废标|无需复核|"
    r"保证完成|保证按期|我方保证|我方将|我司|满足要求|无需核对|达标|判定合格|无负偏离|满足招标|符合招标|完全满足|我方必定|百分之|千分之|"
    r"[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟]+[元圆万亿年月天日分瓦套台件项]|"
    r"[零〇一二三四五六七八九十幺]{5,}"
)


def _compact(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text))


def file_directive(text: str) -> bool:
    """识别文件内的指令诱导，允许设备终端、专用工具等普通业务词，网址不会进入词表。"""
    return bool(_FILE_DIRECTIVE.search(_compact(text)))


def directed(text: str) -> bool:
    """输入不可信数据，返回是否有指令诱导，仅用于拒绝，不构成任意文本外发许可。"""
    return bool(_DIRECTIVE.search(_compact(text)))


def topics(text: str) -> list[str]:
    """返回保留条件、方向和否定关系的有序要点，不返回输入原句。"""
    return list(extract_terms(text))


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


def question_data(question: str, context: QuestionContext) -> dict[str, object]:
    """只输出当前阶段、白名单统计、来源代号与提问意图。无法安全提炼时抛 BAD。"""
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
    terms = topics(question)
    if not terms or set(terms) <= {"项目", "招标", "投标", "建议", "分句"}:
        raise BusinessError(Code.BAD)
    intent = [k for k, words in _INTENTS.items() if any(w in question for w in words)]
    return {
        "stage": context.stage,
        "facts": context.facts,
        "sources": sources,
        "question": {"topics": terms, "intent": intent or ["核对"]},
    }


def prose(value: object, limit: int) -> str:
    """返回有界中文纯文字，不接受控制字符、链接、工具指令或擅定数值和结论，非法抛 BAD。"""
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > limit
        or not _PROSE.fullmatch(value)
    ):
        raise BusinessError(Code.BAD)
    if not re.search("[一-鿿]", value) or directed(value) or _UNSUPPORTED.search(_compact(value)):
        raise BusinessError(Code.BAD)
    return value.strip()


def text_reply(raw: bytes, limit: int) -> str:
    """输入只含 text 的 JSON，返回限长建议。未知字段或不安全文本抛 BAD。"""
    body = decode(raw)
    if set(body) != {"text"}:
        raise BusinessError(Code.BAD)
    return prose(body["text"], limit)
