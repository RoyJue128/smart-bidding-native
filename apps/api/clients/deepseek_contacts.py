# 从签字栏、角色标签、电话及相邻表格列提取本机联系人候选，用于同一文件内去标识。
# 不猜测无上下文的普通短语，不处理授权、不保留跨文档缓存。
import re
import unicodedata

from apps.api.clients.deepseek_isolation import compact

_ROLE = (
    r"联\s*[系络]\s*人|姓名|法定代表人|法人代表|代理人|受托人|经办人|授权代表|投标人代表|"
    r"授权委托人|项目经理|负责人|签字人|签字栏|签署人|签章人|签名栏|签字|签名|签署|签章"
)
_SUFFIX = (
    r"(?:\s*+(?:(?:及|或|/)\s*+)?(?:盖章|公章|签字|签名|签章|签署|姓名|电话|联系方式|手机号)){0,4}"
)
_LABEL = rf"(?:{_ROLE})\s*+[(【]?{_SUFFIX}[)】]?"
_SEP = r"[\s:＝=|丨/＿_—\-、]*+"
_NAME = r"([一-鿿](?:[ ·][一-鿿]){1,5}|[一-鿿][一-鿿·]{1,5}?)"
_EDGE = (
    r"(?=$|[\s\d()，。；、:：;,.|丨/【】_+\-]|负责|联系电话|电话|手机|电子邮|邮箱|"
    r"应当|须|要求|签字|确认|提交|签署|盖章)"
)
_LABELED = re.compile(rf"{_LABEL}{_SEP}(?:[为是]{_SEP})?{_NAME}{_EDGE}")
_SIGNATURE = re.compile(rf"(?:^|[，,;；:\t|丨])\s*{_NAME}\s*\((?:项目|技术|商务)?{_LABEL}\)")
_TEL_HEADER = re.compile(r"(?:联系电话|固定电话|电话|座机|固话|传真|联系方式)")
_PENDING = re.compile(rf"{_LABEL}{_SEP}$")
_CELL = re.compile(rf"^{_SEP}{_NAME}{_EDGE}")
_COLUMNS = re.compile(r"[|丨\t]|\s{2,}")
_PHONE = r"(?:\+?86[\s\-]*)?(?:1|[(]?0)(?:[\s().\-—]*\d){9,11}(?!\d)"
_PHONE_NAME = re.compile(
    rf"(?:^|[|丨,，；;、:\t])\s*{_NAME}[\s:/|丨(,，]+(?:电话|手机号|手机)?{_SEP}(?={_PHONE})"
)
_NOT_NAME = re.compile(
    r"^(?:要求|签字|签章|签名|盖章|公章|电话|手机|传真|邮箱|联系|电子|姓名|负责人|"
    r"不得|不应|应|需|须|可|如何|是否|请|信息|清单|名单|资格|的|由|为|或|及|说明|"
    r"填写|核对|确认|变更|验收|现场|投标|设备|技术|日期|时间|编号|单位|部门|职务|职责|序号|"
    r"材料|交付|抽检|含税|报价|价格|费用|金额|项目编号|保证金|通信|供应|服务|采购|技术参数)"
)
_EMAIL_BOUNDARY = re.compile(
    r"(?i)(?:[a-z0-9._%+\-]\s*+){1,64}@\s*+"
    r"(?:[a-z0-9\-]\s*+){1,63}(?:\.\s*+(?:[a-z0-9\-]\s*+){1,63}){1,8}"
)
_HIDDEN = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")


def _normalized(value: str) -> str:
    return _HIDDEN.sub("", unicodedata.normalize("NFKC", value)).strip()


def _columns(previous: str, current: str) -> list[str]:
    headers = _COLUMNS.split(previous.strip("|丨 "))
    fields = _COLUMNS.split(current.strip("|丨 "))
    if len(headers) < 2 or len(headers) != len(fields):
        return []
    found = []
    for label, value in zip(headers, fields, strict=True):
        if _PENDING.search(label) and (match := _CELL.match(value)):
            found.append(match[1])
        elif _TEL_HEADER.search(label) and re.fullmatch(r"\d{7,8}", compact(value)):
            found.append(value)
    return found


def _mail_parts(prior: str, value: str) -> tuple[str, ...]:
    # 真实换行后可能分章、分包，必须在原序处理时登记两个局部标识，不能只在单句内找 @。
    if "@" not in prior and "@" not in value:
        return ()
    joined = prior + "\n" + value[:254]
    for match in _EMAIL_BOUNDARY.finditer(joined):
        pieces = match[0].strip().split("\n")
        if len(pieces) == 2:
            return tuple(key for item in pieces if (key := compact(item)))
    return ()


def contacts(previous: str, current: str) -> tuple[str, ...]:
    """只在相邻授权行内按角色、表头和编号格式找人名，返回可用于本机替换的词。"""
    value = _normalized(current)
    prior = _normalized(previous)
    names = _LABELED.findall(value) + _PHONE_NAME.findall(value) + _SIGNATURE.findall(value)
    if prior:
        if _PENDING.search(prior) and (match := _CELL.match(value)):
            names.append(match[1])
        names.extend(_columns(prior, value))
    persons = tuple(compact(name) for name in names if not _NOT_NAME.search(compact(name)))
    return persons + _mail_parts(prior, value)
