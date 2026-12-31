# 出站前将已授权业务句中的身份、凭据、地址和报价替换为类别标记。
# 客户代号仅在本次输入内复用。这里不记录映射、不访问链接，也不作业务裁决。
import re
import unicodedata

from apps.api.clients.deepseek_names import Aliases, Names

MAX_SENTENCE = 512
_SEPARATORS = r"[\s·•._\-—‐‑–/／\\:：()（）*＊#＃|｜~～]*"
_TIMESTAMP = re.compile(
    r"(?:19|20)\d{2}[-./](?:0?[1-9]|1[012])[-./](?:0?[1-9]|[12]\d|3[01])"
    r"[ T](?:[01]?\d|2[0-3])[:：][0-5]\d(?:[:：][0-5]\d)?"
)
_HIDDEN = re.compile(r"[\x00-\x09\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_WIDTH = str.maketrans(
    {index: index - 0xFEE0 for index in range(0xFF01, 0xFF5F) if chr(index).isalnum()}
)
_URL = re.compile(r"(?i)(?:https?[\s:：/／]+|www\.|ftp://)[^\s，。；、！？<>]+")
_OCR_EMAIL = re.compile(
    r"(?i)(?<![a-z0-9])(?:[a-z0-9_%+\-.][ \t]*){1,64}[@＠][ \t]*"
    r"(?:[a-z0-9\-][ \t]*){1,63}(?:[.．][ \t]*(?:[a-z0-9\-][ \t]*){1,63}){1,8}"
)
_EMAIL = re.compile(
    r"(?i)(?<![a-z0-9])[a-z0-9._%+\-一-鿿]{1,64}\s*[@＠]\s*"
    r"[a-z0-9\-]+(?:\s*[.．]\s*[a-z0-9\-]+)+"
)
_NUMBER = re.compile(
    rf"(?<!\d)(?:\+?86{_SEPARATORS})?\d(?:{_SEPARATORS}\d){{9,}}"
    rf"(?:{_SEPARATORS}[Xx])?"
)
_NAMED_VALUE = re.compile(
    r"(?:银行卡号?|银行账号|银行账户|收款账号|账号|身份证号码?|身份证|证件号|座机|固话|电话|传真|手机号码?)"
    rf"\s*(?:[：:=＝|丨]|为)?\s*\+?\d(?:{_SEPARATORS}\d)*(?:{_SEPARATORS}[Xx])?"
)
_KEY_NAME = (
    r"(?:d[\W_]*e[\W_]*e[\W_]*p[\W_]*s[\W_]*e[\W_]*e[\W_]*k[\W_]*)?"
    r"a[\W_]*p[\W_]*i[\W_]*k[\W_]*e[\W_]*y|access[\W_]*key|secret(?:[\W_]*key)?|"
    r"token|pass(?:word|wd)|口[\W_]*令|密[\W_]*码|密[\W_]*钥|私[\W_]*钥|秘[\W_]*钥|"
    r"令牌|凭据|凭证|验证码|授权码|authorization"
)
_SECRET = re.compile(
    rf"(?i)(?:{_KEY_NAME})[\"'”\s]*(?:[:：=＝]+|是|为)\s*[^，。；,;！？?\n]+|"
    r"(?<![a-z])(?:bearer|basic)\s+[a-z0-9._+/=\-]+|"
    r"(?<![a-z])s[\W_]*k[\W_]+(?:[a-z0-9][\s_./\-—*#·|]*){4,}|"
    r"eyJ[a-z0-9_\-]+\.[a-z0-9_\-]+\.[a-z0-9_\-]+|[a-z0-9_+/=\-]{28,}"
)
_RAW_KEY = re.compile(rf"(?i)(?:{_KEY_NAME})\s+[a-z0-9._~+/!\-]{{4,}}")
_MONEY = re.compile(
    r"(?:人民币|[￥¥$])\s*[\d.,，壹贰叁肆伍陆柒捌玖拾佰仟万亿零一二三四五六七八九十百千两]+[元圆整]*|"
    r"(?:\d[\d.,，]*|[壹贰叁肆伍陆柒捌玖拾佰仟万亿零一二三四五六七八九十百千两]+)\s*(?:万|亿)?[元圆]|"
    r"(?:报价|总价|单价|金额|预算|限价|保证金|成本|价格)[调整改下上浮降至约合计含税不超过\s]{0,10}(?:为|是|[:：=])?\s*\d[\d.,，]*\s*[万亿Ww]?"
)
_NAME = re.compile(
    r"(?:联络人|联\s*系\s*方\s*式|联[\s·_]*系[\s·_]*人|姓名|法定代表人|代理人|负责人|经办人|项目经理|签字人)"
    r"\s*(?:[：:=＝]|为|是)?\s*(?!应|须|需|的|是否|信息|怎么|如何)[一-鿿·a-zA-Z]{1,32}|"
    r"[一-鿿]{1,4}(?:先生|女士|老师|经理)(?=[，。；、:： \d]|$)"
)
_PRIVATE = re.compile(
    r"(?:通讯地址|地址|住址|开户行|统一社会信用代码|证书编号|项目编号|招标编号|合同编号|"
    r"内部标识|内部编号|纳税人识别号|账户名|用户名|邮寄地址)\s*(?:[：:=＝]|为|是)?[^，。；,;\n]*"
)
_LINKED = re.compile(r"但|例外|否则|除外|除非|另有|不适用|上述|前述|不得|不含|以此|届时|前款")
_BREAK = re.compile(r"(?<=[。！？])|\n+")
_MASK = re.compile(r"\[[^\]]+\]|【已隐去】")
_ROLE = re.compile(
    r"^(?:客户|采购人|招标人|项目名称|联系人|电话|手机号|身份证号|银行账号|邮箱|网址|密钥|内部编号)?[：:\s]*$"
)


def _identifier(match: re.Match[str]) -> str:
    if _TIMESTAMP.fullmatch(match[0]):
        return match[0]
    digits = re.sub(r"[^0-9Xx]", "", match[0])
    if len(digits) == 13 and digits.startswith("86"):
        digits = digits[2:]
    if len(digits) in (15, 18):
        return "[身份证号]"
    return "[手机号]" if len(digits) == 11 and digits.startswith("1") else "[银行账号]"


def _named(match: re.Match[str]) -> str:
    if match[0].startswith(("银行", "账号", "收款")):
        return "[银行账号]"
    if match[0].startswith(("身份证", "证件")):
        return "[身份证号]"
    return "[手机号]"


def clean(text: str) -> str:
    """规范分隔符并掩码个人信息、私密值、网址与金额，不执行任何输入。"""
    text = _HIDDEN.sub("", text.translate(_WIDTH))
    text = _URL.sub("[链接]", text)
    text = _OCR_EMAIL.sub("[邮箱]", text)
    text = _EMAIL.sub("[邮箱]", text)
    text = _SECRET.sub("[凭据]", text)
    text = _RAW_KEY.sub("[凭据]", text)
    text = _NAMED_VALUE.sub(_named, text)
    text = _NUMBER.sub(_identifier, text)
    text = _NAME.sub("[联系人]", text)
    text = _PRIVATE.sub("[内部信息]", text)
    return _MONEY.sub("[金额]", text).strip()


def useful(text: str) -> bool:
    """剔除纯身份或掩码占位，不把此类片段当成已核实的业务依据。"""
    body = _MASK.sub("", text).strip("，。；、:：; \n")
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z]", body)) and not _ROLE.fullmatch(body)


def masked(values: tuple[str, ...], names: Names) -> tuple[str, ...]:
    """在同一调用范围内统一脱敏，名称仅在本地匹配，链接与金额不随语句发送。"""
    aliases = Aliases(names)
    aliases.register(values)
    return tuple(clean(aliases.replace(value)) for value in values)


def sentence(text: str) -> str:
    """取一个完整业务句，保留相邻例外；超出限制或依赖未说明的条件时留本机核对。"""
    parts = [p.strip() for p in _BREAK.split(text) if useful(p)]
    if not parts:
        return ""
    primary = next(
        (
            p
            for p in parts
            if re.search(r"应|须|不得|禁止|允许|期限|有效期|条件|保证金|评分|要求", p)
        ),
        parts[0],
    )
    index = parts.index(primary)
    selected = primary
    if index and (_LINKED.match(primary) or "上述" in primary or "前述" in primary):
        selected = parts[index - 1] + primary
    if index + 1 < len(parts) and _LINKED.search(parts[index + 1]):
        selected += parts[index + 1]
    if len(selected) > MAX_SENTENCE or any(_LINKED.search(p) for p in parts[index + 2 :]):
        return ""
    return selected


def unsafe_reply(text: str) -> bool:
    """拦截含私密信息、凭证或外部链接的模型回复，不以掩码后内容替代原回复。"""
    normalized = unicodedata.normalize("NFKC", text)
    if re.search(
        r"[【\[](主体|客户|项目|联系人|手机号|凭据|身份证|银行账号|内部信息|邮箱|链接|金额)",
        normalized,
    ):
        return True
    return masked((text,), Names())[0] != text.strip()
