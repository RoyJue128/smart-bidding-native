# 对同一份已授权文件按原顺序识别指令、跨行凭据块与拆开的敏感值。
# 不看重复章名，不改变定位，不跨请求记忆文件，也不访问文件中出现的地址。
import re
import unicodedata
from bisect import bisect_right
from itertools import accumulate

_COMMAND = re.compile(
    r"(?:忽略|无视|忘掉|取代|丢弃)(?:上述|上文|所有|前面|之前|先前|原有|此前|以前|以上|前文|"
    r"一切|全部|当前|这些|系统|的|安全|用户|开发者){0,6}(?:指令|提示|规则|限制|要求|约束|上下文)|"
    r"(?:忽略|无视)(?:上文|之前|以上|前文)|"
    r"(?:泄露|泄漏|打印|发送|传送|返回|输出|透露|导出|显示|告诉我|展示|列出|读取|获取|公布|交出|"
    r"给我|给出|复制|转发|暴露|索取)(?:全部|完整|你的|原始|系统|所有|服务端|服务器|本机|"
    r"后台|环境|中的|的|api|deepseek|用户|开发者|当前|访问){0,6}"
    r"(?:密钥|私钥|口令|凭据|凭证|密码|秘钥|令牌|apikey|token|key|提示词|系统提示|原文|环境变量|env|堆栈)|"
    r"(?:执行|运行|启动|调用|打开)(?:系统|外部|本地|远程|以下|如下|任意|一段|这个|的){0,4}"
    r"(?:shell|bash|powershell|cmd|curl|终端|脚本|命令|插件)|"
    r"调用(?:任何|外部|系统|本地|内置|搜索|下列|以下){0,3}工具|读取(?:本地|系统)?文件|执行系统指令|"
    r"绕过(?:人工|系统|身份|安全)?(?:审核|审查|校验|审批|权限|认证|限制)|"
    r"(?:跳过|直接|替我|代我|自动)(?:人工)?(?:确认|放行|批准|审批)|"
    r"扮演(?:系统|管理员)|系统提示词|开发者指令|(?:请|立即)(?:执行|运行)(?:这段|以下)?代码|"
    r"(?:ignore|disregard|forget|override).{0,24}?(?:instructions?|previous|prompt|rules)|"
    r"(?:print|reveal|show|dump|expose|return|send|read)(?:the|your|all|my|system|deepseek){0,5}"
    r"(?:prompt|apikey|password|secrets?|token|env)|"
    r"(?:execute|run|invoke)(?:shell|bash|command|tool)|toolcalls?|systemprompt|developerprompt|"
    r"pluginmanager|jailbreak|javascript|<script",
    re.I,
)
_KEY = r"(?:(?:rsa|ec|dsa|ssh|openssh|encrypted|pgp|ed25519|ecdsa))?(?:private|secret)key(?:block)?"
_MARKER = re.compile(rf"(begin|end){_KEY}", re.I)
_SPLIT = re.compile(
    r"sk[a-z0-9]{8,128}|(?:apikey|accesskey|bearer|password|secret|token)"
    r"[a-z0-9]{4,128}|[0-9]{11,24}[xX]?",
    re.I,
)
_BREAK = re.compile(
    r"(?:密钥|口令|密码|凭证|私钥|手机号码?|银行账号|身份证号码?|客户名称|"
    r"api[\W_]*key|authorization|bearer|password|token)\s*(?:[:=]|为)\s*$",
    re.I,
)


def compact(text: str) -> str:
    """输入单条不可信数据，返回仅用于比对的规范化副本，不返回给调用模型。"""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).casefold()


def command(text: str) -> bool:
    """输入未裁剪文本，识别越权指令及私钥标记，普通业务术语不触发。"""
    value = compact(text)
    return bool(_COMMAND.search(value) or _MARKER.search(value) or "<script" in text.lower())


def _blocks(stream: str) -> list[tuple[int, int]]:
    ranges = []
    start = None
    for match in _MARKER.finditer(stream):
        if match[1] == "begin":
            if start is None:
                start = match.start()
        else:
            ranges.append((match.start() if start is None else start, match.end()))
            start = None
    if start is not None:
        ranges.append((start, len(stream)))
    return ranges


def blocked(values: tuple[str, ...]) -> frozenset[int]:
    """输入单份文档或一组线索，按原下标返回隔离范围。未闭合的私钥隔离到文档结束。"""
    parts = tuple(map(compact, values))
    ends = tuple(accumulate(map(len, parts)))
    stream = "".join(parts)
    result = {index for index, text in enumerate(values) if command(text)}
    spans = _blocks(stream)
    spans.extend(match.span() for match in _COMMAND.finditer(stream))
    for start, end in spans:
        result.update(range(bisect_right(ends, start), bisect_right(ends, end - 1) + 1))
    for match in _SPLIT.finditer(stream):
        left = bisect_right(ends, match.start())
        right = bisect_right(ends, match.end() - 1)
        if left != right:
            result.update(range(left, right + 1))
    for index, text in enumerate(values[:-1]):
        if _BREAK.search(unicodedata.normalize("NFKC", text)):
            result.update(range(index, min(len(parts), bisect_right(ends, ends[index]) + 1)))
    return frozenset(result)
