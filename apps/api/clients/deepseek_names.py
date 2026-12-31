# 根据服务授权和文档中的客户角色建立本机映射；文件和问题均不能授予公开权限。
# 仅保存本次调用的对应关系。不得把原名单、私有标题和内部代号发给模型。
import re
import unicodedata
from dataclasses import dataclass, field

from apps.api.clients.deepseek_contacts import contacts
from apps.api.clients.deepseek_isolation import compact
from apps.api.clients.deepseek_terms import ORDINAL
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Line

_CLIENT = (
    r"客户(?:单位)?|招标人|采购人|采购方|甲方|业主(?:单位)?|需方|建设单位|采购单位|"
    r"招标单位|委托人|采购机构|项目单位|买方|最终用户"
)
_LABEL = re.compile(
    rf"(?:{_CLIENT})(?:全称|名称|简称)?\s*(?:[：:=＝]|为|是)\s*"
    r"([^，。；,;【\[\n（(]{1,100})"
)
_ALIAS = re.compile(r"(?:以下)?简称\s*[:：为]?\s*[“「\"‘]?([一-鿿A-Za-z0-9·]{2,40})")
_TITLE = re.compile(
    r"(?:工作台|内部|采购|招标)?项目(?:名称|全称|名|标题)\s*(?:[：:=＝]|为|是)\s*"
    r"([^，。；,;！？?\n]{1,160})"
)
_COMPANY = re.compile(
    r"客户[^，。；,;\n]{1,32}?公司|(?:合成|匿名|测试)甲方|"
    r"[一-鿿A-Za-z0-9（）()·]{2,50}(?:有限公司|集团公司|股份公司|有限责任公司|有限合伙企业)"
)
_SUFFIX = re.compile(r"公司|集团|中心|银行|研究院|局|学校|大学|医院|分部|委员会|办公室")
_PENDING = re.compile(rf"(?:{_CLIENT})(?:全称|名称)?[：:\s]*$")
_NAME_BREAK = re.compile(r"(?=须|应按|负责|要求|将于|发布|组织|提供|拟于|采购项目)")


def _names(value: str) -> tuple[str, ...]:
    names = []
    for match in _LABEL.finditer(value):
        name = _NAME_BREAK.split(match[1], 1)[0].strip(" “”\"'《》")
        if len(name) >= 2:
            names.append(name)
    if names:
        names.extend(_ALIAS.findall(value))

    return tuple(names)


def private_names(lines: tuple[Line, ...]) -> tuple[str, ...]:
    """从原序授权行返回客户、明确简称和具名联系人的本机禁发词，首次出现优先。"""
    result: dict[str, None] = {}
    previous = ""
    for line in lines:
        current = line.text.strip()
        if previous and _PENDING.search(previous):
            current = previous.rstrip("：: ") + "：" + current
        elif _LABEL.search(previous) and not _SUFFIX.search(previous) and _SUFFIX.search(current):
            current = previous + current
        result.update(dict.fromkeys(_names(current)))
        result.update(dict.fromkeys(contacts(previous, line.text)))
        if result and current.startswith(("（", "(", "简称", "以下简称")):
            result.update(dict.fromkeys(_ALIAS.findall(current)))
        previous = line.text.strip()[-120:]
    return tuple(result)


def _matches(value: str, names: dict[str, str]) -> str:
    if not names:
        return value
    # OCR 常在名称内部插入空格、短横或零宽字符。只用规范副本找区间，不改写技术单位和数值。
    normalized = compact(value)
    hits: list[tuple[int, int, str]] = []
    for key, code in names.items():
        start = normalized.find(key)
        while start >= 0:
            hits.append((start, start + len(key), code))
            start = normalized.find(key, start + len(key))
    if not hits:
        return value
    indices = [i for i, char in enumerate(value) for _ in compact(char)]
    if len(indices) != len(normalized):
        return "[内部信息]"
    pieces: list[str] = []
    last = 0
    for begin, end, code in sorted(hits, key=lambda hit: (hit[0], -hit[1])):
        if indices[begin] >= last:
            pieces.extend((value[last : indices[begin]], code))
        last = max(last, indices[end - 1] + 1)
    return "".join(pieces) + value[last:]


def _tuple(gate: object, key: str) -> tuple[str, ...]:
    group = getattr(gate, key, ())
    if type(group) is not tuple or any(type(name) is not str or not name.strip() for name in group):
        raise BusinessError(Code.BAD)
    return group


_COMMON = frozenset(
    "项 标 章 条 一 二 三 项目 技术 标书 招标 投标 采购 试验 测试 服务 材料 工程 "
    "验收 方案 文件 设备 要求 核对 审核 合同 报价 公司 系统 资格 评审".split()
)
_PROJECT_LABEL = re.compile(
    r"(?:项目名(?:称)?|标题|项目编号|招标编号|内部编号|编号|代号)(?:为|是)?"
)


def _project_echo(value: str, text: str, term: str) -> bool:
    token = compact(term)
    if not token or token not in text:
        return False
    # 仅服务区分来源的短标题和编号可做边界判断。姓名、客户及其简称从不走此分支。
    if token not in _COMMON and not re.fullmatch("[a-z0-9]{1,2}", token):
        return True
    if text == token or any(text.startswith(token, m.end()) for m in _PROJECT_LABEL.finditer(text)):
        return True
    visible = unicodedata.normalize("NFKC", value).casefold()
    if token.isdigit():
        # 序号及有单位的业务数字由下游各技能按用途和证据独立核验。
        visible = ORDINAL.sub("", visible)
        visible = re.sub(
            r"(?:第|共|按|分)?\d+(?=条|步|点|阶段|部分|方面|天|日|小时|分钟|秒)", "", visible
        )
    boundary = "a-z0-9" if token.isascii() else "一-鿿"
    phrase = r"[\W_]*".join(map(re.escape, token))
    return bool(re.search(rf"(?<![{boundary}]){phrase}(?![{boundary}])", visible))


@dataclass(frozen=True, repr=False)
class Names:
    private: tuple[str, ...] = ()
    titles: tuple[str, ...] = ()
    companies: tuple[str, ...] = ()
    project_terms: tuple[str, ...] = ()

    def check(self, value: object) -> None:
        """检查回包的自然语言字段，命中服务绑定的私名时拒绝整包，抛 BAD。"""
        if not self.private and not self.project_terms:
            return
        if isinstance(value, list):
            for item in value:
                self.check(item)
        if not isinstance(value, dict):
            return
        for key, item in value.items():
            if key not in ("title", "text") or not isinstance(item, str):
                self.check(item)
                continue
            text = compact(item)
            if any(token in text for name in self.private if (token := compact(name))):
                raise BusinessError(Code.BAD)
            if any(_project_echo(item, text, term) for term in self.project_terms):
                raise BusinessError(Code.BAD)

    @classmethod
    def bound(cls, gate: object) -> "Names":
        """读取服务端授权，缺省无公开许可，非法容器或内容抛 BAD。"""
        return cls(
            _tuple(gate, "private_names"),
            _tuple(gate, "public_titles"),
            _tuple(gate, "public_companies"),
            _tuple(gate, "project_terms"),
        )


@dataclass(repr=False)
class Aliases:
    names: Names
    table: dict[str, str] = field(default_factory=dict)

    def alias(self, value: str) -> str:
        """在本轮范围内稳定编号，不携带文件标识。"""
        key = compact(value)
        if not key:
            return "[内部信息]"
        return self.table.setdefault(key, f"[主体{len(self.table) + 1}]")

    def register(self, values: tuple[str, ...]) -> None:
        """在处理各行前登记禁发项，避免先提及客户简称后声明客户角色时泄漏。"""
        for name in (*self.names.private, *self.names.project_terms):
            self.alias(name)
        previous = ""
        for value in values:
            for name in (*_names(value), *contacts(previous, value)):
                self.alias(name)
            previous = value[-120:]

    def _title(self, match: re.Match[str]) -> str:
        title = match[1].strip()
        if title in self.names.titles or any(item in compact(title) for item in self.table):
            return match[0]
        if re.search(
            r"采购|改造|工程|建设|供应|安装|维保|设备|服务|监测|系统|检测|终端|升级", title
        ):
            return match[0]
        return "[项目]"

    def replace(self, value: str) -> str:
        """只保留有明确授权的公开名称，禁发词优先，未知机构按潜在客户处理。"""
        text = _TITLE.sub(self._title, value)
        text = _matches(text, self.table)
        text = _LABEL.sub(lambda m: self.alias(m[1].strip()), text)
        return _COMPANY.sub(self._company, text)

    def _company(self, match: re.Match[str]) -> str:
        if any(match[0].endswith(value) for value in self.names.companies):
            return match[0]
        return self.alias(match[0])
