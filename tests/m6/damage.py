"""对本轮内存 DOCX 制造可复现的单点差异，保留其他容器成员及样式。
只处理本机测试输出，不从外部读文件，不伪造差异证明。
"""

import re
from collections.abc import Callable
from importlib import import_module
from io import BytesIO
from xml.etree.ElementTree import Element
from zipfile import ZipFile

from tests.m6.baseline import LINE_ONE, LINE_TWO

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PART = "word/document.xml"
XML_LIMIT = 16 * 1024 * 1024
MARKER = "核对首段".encode()


def xml(data: bytes) -> Element:
    """解析受限的生成文件 XML，禁止外部实体与文档类型。"""
    assert len(data) <= XML_LIMIT
    element = import_module("defusedxml.ElementTree").fromstring(data, forbid_dtd=True)
    assert isinstance(element, Element)
    return element


def document(docx: bytes) -> Element:
    """返回唯一文档主体，缺件、重复成员或尺寸越界时失败。"""
    with ZipFile(BytesIO(docx)) as source:
        assert len(set(source.namelist())) == len(source.namelist())
        assert source.getinfo(PART).file_size <= XML_LIMIT
        [body] = xml(source.read(PART)).findall(WORD + "body")
        return body


def rewrite(docx: bytes, alter: Callable[[bytes], bytes]) -> bytes:
    """仅改动指定的主文档 XML，要求差异真实存在并且改后仍可解析。"""
    target = BytesIO()
    with ZipFile(BytesIO(docx)) as source, ZipFile(target, "w") as result:
        original = source.read(PART)
        changed = alter(original)
        assert original != changed
        for item in source.infolist():
            payload = changed if item.filename == PART else source.read(item)
            result.writestr(item, payload)
    content = target.getvalue()
    document(content)
    return content


def typo(data: bytes) -> bytes:
    """替换一字，保持字符总数不变，检验仅凭长度无法放行。"""
    assert data.count(MARKER) == 1
    return data.replace(MARKER, "核对末段".encode())


def reorder(data: bytes) -> bytes:
    """交换非相邻两段的全部文本，不交换结构标签或位置代号。"""
    first, second = LINE_ONE.encode(), LINE_TWO.encode()
    assert data.count(first) == data.count(second) == 1
    before, rest = data.split(first)
    middle, after = rest.split(second)
    return before + second + middle + first + after


def _remove(data: bytes, start: bytes, end: bytes, anchor: bytes) -> bytes:
    offset = data.index(anchor)
    begin = data.rindex(start, 0, offset)
    finish = data.index(end, offset) + len(end)
    return data[:begin] + data[finish:]


def drop_cell(data: bytes) -> bytes:
    """漏掉分项报价的整格，防止文本拼接掩盖列偏移。"""
    return _remove(data, b"<w:tc>", b"</w:tc>", "计价范围".encode())


def drop_page(data: bytes) -> bytes:
    """删整页的实际内容和分页段落，保留压缩包中的原图。"""
    index = data.index(b"<a:blip ")
    begin = list(re.finditer(rb"<w:p(?=[ >])", data[:index]))[-1].start()
    end = data.index(b"</w:p>", index) + len(b"</w:p>")
    assert b'role="attachment"' in data[begin:end]
    return data[:begin] + data[end:]


def wrong_image(data: bytes) -> bytes:
    """保留图页，把第一张证书图的关系改到本轮另一授权材料，来源必须撤销。"""
    refs = re.findall(rb'<a:blip [^>]*?r:embed="([^"]+)"', data)
    assert len(refs) == 4 and refs[0] != refs[1]
    return data.replace(b'r:embed="' + refs[0] + b'"', b'r:embed="' + refs[1] + b'"', 1)
