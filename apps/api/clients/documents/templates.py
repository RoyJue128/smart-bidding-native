# 仅在第六章识别来源可定位的正式格式标题和显式槽位，不拼造缺失表单。
# 同一原文的字段保留首次出现顺序；具体套打留给后续排版模块。
import re
from dataclasses import replace

from apps.api.domain.tenders import Line

_HEADING = re.compile(
    r"^(?:格式|附录|附件|表)?\s*(?:[0-9.]+|[一二三四五六七八九十]+)?[、.：:\s]*"
    r"(?:[一二三四五六七八九十]+、)?"
    r"(?P<name>[\u4e00-\u9fffA-Za-z0-9/（）()、及]{1,64})"
)
_FORM = re.compile(
    r"^(?:投标函|投标书|报价表|授权书|授权委托书|开标一览表|偏离表|专项承诺书|"
    r"(?:法定代表人|商务|技术|分项|专项|报价|投标|投标人|履约|设备|供货|资格|差异).{0,24}"
    r"(?:表|书|清单|文件|资料|证明|承诺|响应|方案|保证金|函))$"
)
_SLOT = re.compile(
    r"[【{［\[]+([\w\u4e00-\u9fff（）/ ]{1,32})[】}］\]]+|"
    r"([\u4e00-\u9fff]{1,20})\s*[:：]\s*[_＿]{2,}"
)
_NUMBERED = re.compile(
    r"^(?:\d{1,2}[.、]\s*)?[一二三四五六七八九十]+、|^(?:表|格式|附件)\s*[\d一二三四五六七八九十]"
)


def template(chapter: str, text: str) -> tuple[str, tuple[str, ...]]:
    """按章和原文提取格式名称及显式字段，无可靠标题返回空元组与空名。"""
    if chapter not in {"第六章", "第6章"}:
        return "", ()
    heading = text.strip().lstrip("#- ").replace("**", "")
    if heading.startswith(chapter):
        heading = heading[len(chapter) :].lstrip(" ：:、")
    heading = re.split(r"[（(：:\t【{\[]", heading, maxsplit=1)[0].strip()
    match = _HEADING.match(heading)
    if not match:
        return "", ()
    name = match["name"]
    if not _FORM.fullmatch(name) and not _NUMBERED.match(heading):
        return "", ()
    return name, _fields(text)


def _fields(text: str) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys((a or b).strip() for a, b in _SLOT.findall(text) if (a or b).strip())
    )


def collect_slots(lines: tuple[Line, ...]) -> tuple[Line, ...]:
    """按第六章同包标题边界归集原件槽位，未出现的字段不推测，返回保留原文的行。"""
    result = list(lines)
    active: int | None = None
    fields: dict[str, None] = {}
    for index, line in enumerate(lines):
        if active is not None:
            heading = lines[active]
            if line.template or (line.package, line.chapter) != (heading.package, heading.chapter):
                result[active] = replace(heading, fields=tuple(fields))
                fields = {}
                active = None
        if line.template:
            active = index
        if active is not None:
            fields.update(dict.fromkeys(_fields(line.text)))
    if active is not None:
        result[active] = replace(lines[active], fields=tuple(fields))
    return tuple(result)
