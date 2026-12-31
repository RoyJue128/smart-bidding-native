# 校验无网解析进程输出，按阅读顺序生成稳定行号、章节、条号、包引用与补遗意图。
# 只记录来源信息，不选包、不判断风险、不代替人工裁决。
import re
from dataclasses import dataclass
from typing import Annotated
from unicodedata import normalize

from pydantic import Field, TypeAdapter, ValidationError

from apps.api.clients.documents.ocr import TENDER, process
from apps.api.clients.documents.parse import MAX_OUTPUT, MAX_PAGES, MAX_TEXT, WORD, _message
from apps.api.clients.documents.templates import collect_slots, template
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Line, Package, Split

type Coordinate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
type Box = tuple[Coordinate, Coordinate, Coordinate, Coordinate]
type Page = Annotated[int, Field(ge=1, le=MAX_PAGES)]
type Text = Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]
type Score = Annotated[str, Field(pattern=r"^(?:0(?:\.\d+)?|1(?:\.0+)?)$")]
type Row = tuple[Text, Page | None, Box | None, Score | None, bool, str, bool]
_OUTPUT = TypeAdapter(
    tuple[Page, Annotated[tuple[Row, ...], Field(min_length=1, max_length=30000)]]
)
_NUM = r"[零〇一二三四五六七八九十百两\d]+"
_PACKAGE = re.compile(
    rf"^(?:[【\[(]?\s*)(?:(?:标包|包件|包号|分包|包|标段)\s*[:#\-]?\s*({_NUM})"
    rf"|第\s*({_NUM})\s*(?:标包|包件|包|标段))(?=$|[\s、.:\-|\])】]|[^\d.])"
)
_COMMON = re.compile(
    r"^[【\[(]?\s*(?:(?:公共|通用|共用)(?:部分|条款|章节|要求|段落|段|条文)?"
    r"|适用所有标包|各包通用|所有标包)(?=$|[\s:、|】\])])"
)
_CHAPTER = re.compile(rf"^第\s*({_NUM})\s*章")
_NUMBER = re.compile(
    rf"^(?:第\s*({_NUM}(?:\.\d+)*)\s*条|(?:条款|编号|表)?\s*"
    r"([*★▲]?\d+(?:\.\d+){0,6})(?=$|[\s:、.()|]))"
)
_TARGET = re.compile(
    r"(?:第|原条款|条款|原文|原|修改|删除|取消|替换|修订|变更|新增|增加|补充)"
    r"\s*[:：]?\s*(?:第)?([*★▲]?\d+(?:\.\d+){0,6})(?=条|款|项|[\s:、,。]|$)"
)
_CHANGE = {
    "delete": r"删除|取消|废止",
    "replace": r"修改为|修订为|变更为|替换为|调整为|修改|替换|更正为",
    "add": r"新增|增加|补充条款",
}
_DIGITS = "零一二三四五六七八九"


def _digits(value: str) -> str:
    if value.isdecimal():
        return value.lstrip("0") or "0"
    val = value.replace("两", "二").replace("〇", "零")
    if re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", val):
        left, _, right = val.partition("十")
        return str(10 * _DIGITS.index(left or "一") + _DIGITS.index(right or "零"))
    return str(_DIGITS.index(val)) if len(val) == 1 and val in _DIGITS else val


def _change(text: str) -> tuple[str, str]:
    actions = [action for action, pattern in _CHANGE.items() if re.search(pattern, text)]
    if len(actions) != 1:
        return "", ""
    targets = set(_TARGET.findall(text))
    leading = _NUMBER.match(text)
    if leading:
        targets.add(leading[1] or leading[2])
    return (actions[0], next(iter(targets))) if len(targets) == 1 else (actions[0], "")


@dataclass
class _Section:
    chapter: str = ""
    package: str = ""
    number: str = ""

    def read(self, raw: str) -> tuple[str, str]:
        """输入原始行，更新显式章节、标包和条号，返回补遗动作和明确目标。"""
        text = normalize("NFKC", raw).strip().lstrip("#- |").replace("**", "").strip()
        heading = _CHAPTER.match(text)
        if heading:
            self.chapter = f"第{heading[1]}章"
            self.number = ""
            text = text[heading.end() :].lstrip(" :、")
        if _COMMON.match(text):
            self.package = ""
            self.number = ""
        package = _PACKAGE.match(text)
        if package:
            self.package = _digits(package[1] or package[2])
            self.number = ""
            text = text[package.end() :].lstrip(" :、-]|)】")
        number = _NUMBER.match(text)
        if number:
            self.number = number[1] or number[2]
        return _change(text)


def _line(section: _Section, index: int, row: Row, pages: int) -> Line:
    text, page, bbox, score, table, path, uncertain = row
    if page and page > pages or bbox and (bbox[0] >= bbox[2] or bbox[1] >= bbox[3]):
        raise BusinessError(Code.BAD)
    if not text.strip() or "\x00" in text or len(path) > 2048:
        raise BusinessError(Code.BAD)
    action, target = section.read(text)
    title, fields = template(section.chapter, text)
    return Line(
        str(index),
        text,
        section.chapter,
        section.number,
        page,
        bbox,
        section.package,
        score,
        table or text.strip().count("|") >= 2,
        title,
        fields,
        target,
        action,
        "" if path.startswith("ocr:") else path,
        uncertain or page is None or bbox is None or score is None,
    )


def _split(raw: bytes) -> Split:
    if len(raw) > MAX_OUTPUT:
        raise BusinessError(Code.BAD)
    try:
        pages, rows = _OUTPUT.validate_json(raw, strict=True)
    except ValidationError:
        raise BusinessError(Code.OFFLINE) from None
    if sum(len(row[0]) for row in rows) > MAX_TEXT:
        raise BusinessError(Code.BAD)
    section = _Section()
    lines = tuple(_line(section, index, row, pages) for index, row in enumerate(rows, 1))
    refs = dict.fromkeys(line.package for line in lines if line.package)
    packages = tuple(Package(ref, f"标包 {ref}") for ref in refs) or (Package("all", "整本"),)
    return Split(pages, packages, collect_slots(lines))


class LocalTenders:
    def split(self, content: bytes, mime: str) -> Split:
        """输入已授权 PDF 或 DOCX 原件和 MIME，返回页、包与行锚点。格式或解析失败拒绝。"""
        if mime not in {"application/pdf", WORD}:
            raise BusinessError(Code.BAD)
        return _split(process(_message(content, mime, 0, ""), "tender", TENDER))
