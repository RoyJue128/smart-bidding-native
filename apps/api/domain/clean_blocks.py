# 将本机解析的历史文本按章切分，仅保留可安全复用的内容。
# 不把原始章名或未核清的旧实体放进检索库，不与工具执行相连。
import re
import unicodedata

from apps.api.domain.library import Block, Entry

_HEADING = re.compile(r"^(?:第[一二三四五六七八九十百零〇\d]+[章篇]|[一二三四五六七八九十]+、)")
_LABEL = re.compile(
    r"^(甲方(?:名称)?|招标人|采购人|业主|客户名称|项目名称|项目名|项目编号|招标编号|标书编号|投标报价|报价|总价|合同金额|投标日期|日期)\s*[:：]\s*(.+)$"
)
_DATE = re.compile(r"(?:19|20)\d{2}\s*(?:年|[./-])\s*\d{1,2}(?:(?:月|[./-])\s*\d{1,2}日?)?")
_RISK = re.compile(
    r"甲方|采购人|采购单位|客户|收货人|联系人|招标人|编号|项目名|项目编号|招标编号|标书编号|报价|单价|总价|金额|人民币|"
    r"公司|集团|研究院|银行|中心|政府|大学|医院|委员会|地址|联系人|身份证|电话|邮箱|"
    r"[\d零〇壹贰叁肆伍陆柒捌玖拾百千万亿]\s*[万亿]?[元圆]|[￥¥$@]|https?://|"
    r"\d{4,}|[A-Za-z]+[-_]?\d|(?:19|20)\d{2}年|[\x00-\x08\x0b-\x1f]"
)
_MAX_BLOCK = 2000
_MAX_BLOCKS = 256
_MARKER = re.compile("【(?:甲方|项目名称|项目编号|报价|日期)】")


def _label(key: str) -> str:
    if "编号" in key:
        return "【项目编号】"
    if key.startswith("项目"):
        return "【项目名称】"
    if "价" in key or "金额" in key:
        return "【报价】"
    if "日期" in key:
        return "【日期】"
    return "【甲方】"


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip()


def _redact(line: str, entities: dict[str, str]) -> str:
    label = _LABEL.fullmatch(line)
    if label:
        return _label(label[1])
    for raw, marker in entities.items():
        line = line.replace(raw, marker)
    return _DATE.sub("【日期】", line)


def _section(chapter: int, page: int, lines: list[str]) -> list[Block]:
    text = "\n".join(lines).strip()
    reduced = _MARKER.sub("", text)
    if not re.search(r"[\u4e00-\u9fffA-Za-z]", reduced) or _RISK.search(reduced):
        return []
    return [
        Block(f"第{chapter}章", text[offset : offset + _MAX_BLOCK], page)
        for offset in range(0, len(text), _MAX_BLOCK)
    ]


def clean(pages: tuple[str, ...], title: str, bid_code: str) -> tuple[Block, ...]:
    """按页及已知旧项目名称、编号返回清洗块。无法确认的页内片段舍弃，超限返回空。"""
    lines = [
        (number, _normalize(line))
        for number, page in enumerate(pages, 1)
        for line in page.splitlines()
        if line.strip()
    ]
    entities = {
        _normalize(v): key
        for v, key in ((title, "【项目名称】"), (bid_code, "【项目编号】"))
        if _normalize(v)
    }
    for _, line in lines:
        match = _LABEL.fullmatch(line)
        if match and len(match[2].strip()) >= 2:
            entities[match[2].strip()] = _label(match[1])
    if len(entities) > _MAX_BLOCKS:
        return ()
    blocks: list[Block] = []
    lines_in_section: list[str] = []
    chapter = 0
    start = 1
    for page, line in lines:
        heading = _HEADING.match(line)
        if page != start or heading:
            blocks.extend(_section(chapter or 1, start, lines_in_section))
            start = page
            lines_in_section = []
        if heading:
            chapter += 1
        else:
            lines_in_section.append(_redact(line, entities))
    blocks.extend(_section(chapter or 1, start, lines_in_section))
    return tuple(blocks) if len(blocks) <= _MAX_BLOCKS else ()


def eligible(item: Entry) -> bool:
    """按已授权最新记录返回是否具备召回条件，未知分类或未清洗记录一律拒绝。"""
    if item.status != "ready" or not item.blocks:
        return False
    return item.kind == "asset" or (item.kind == "history" and item.sanitized is True)
