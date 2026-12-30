# 在隔离进程读取 DOCX 正文及表格结构。原文来自 XML，预览页来自同一版 Office 渲染。
# 仅使用可唯一核对的映射。多义、跨页或缺失时保留原节点，不猜坐标。
from bisect import bisect_right
from collections import Counter
from importlib import import_module
from io import BytesIO
from unicodedata import normalize
from xml.etree.ElementTree import Element
from zipfile import ZipFile

NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PART = "word/document.xml"
MAX_XML = 16 * 1024 * 1024
MAX_DEPTH = 64
MAX_ROWS = 30000
type Box = tuple[float, float, float, float]
type Row = tuple[str, int | None, Box | None, str | None, bool, str, bool]
type Node = tuple[str, str, bool]


def _text(element: Element) -> str:
    text = []
    for child in element.iter():
        if child.tag == NS + "t":
            text.append(child.text or "")
        elif child.tag in {NS + "tab", NS + "br", NS + "cr"}:
            text.append("\t" if child.tag == NS + "tab" else "\n")
    return "".join(text)


def _walk(element: Element, path: str, nodes: list[Node], depth: int) -> None:
    if depth > MAX_DEPTH or len(nodes) > MAX_ROWS:
        raise ValueError
    seen: Counter[str] = Counter()
    for child in element:
        tag = child.tag.removeprefix(NS)
        if tag in {"del", "moveFrom"} or not child.tag.startswith(NS):
            continue
        seen[tag] += 1
        name = f"{path}/w:{tag}[{seen[tag]}]"
        if tag in {"p", "tr"}:
            text = (
                _text(child)
                if tag == "p"
                else "\t".join(_text(c) for c in child.findall(NS + "tc"))
            )
            if text.strip():
                nodes.append((text, name, tag == "tr"))
        else:
            _walk(child, name, nodes, depth + 1)


def paragraphs(content: bytes) -> list[Node]:
    """输入已验 DOCX 字节，返回正文节点原文、结构路径和表格标记。结构无效拒绝。"""
    with ZipFile(BytesIO(content)) as archive:
        if archive.getinfo(PART).file_size > MAX_XML:
            raise ValueError
        root = import_module("defusedxml.ElementTree").fromstring(
            archive.read(PART), forbid_dtd=True
        )
    body = root.find(NS + "body")
    if body is None:
        raise ValueError
    nodes: list[Node] = []
    _walk(body, "/w:document/w:body", nodes, 0)
    return nodes


def _key(value: str) -> str:
    return "".join(normalize("NFKC", value).split())


def _locate(rows: list[Row], node: Node) -> Row:
    text, path, table = node
    pages = {row[1] for row in rows}
    boxes = [row[2] for row in rows if row[2] is not None]
    if len(pages) != 1 or len(boxes) != len(rows) or not boxes:
        return text, None, None, "1", table, path, True
    box = (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )
    return text, rows[0][1], box, "1", table, path, False


def align(nodes: list[Node], rows: list[Row]) -> list[Row]:
    """按 XML 节点与渲染文本查唯一位置，返回带结构路径的行。重复文本和跨页待核对。"""
    native = [row for row in rows if not row[5].startswith("ocr:")]
    pieces = [_key(row[0]) for row in native]
    starts = []
    offset = 0
    for token in pieces:
        starts.append(offset)
        offset += len(token)
    layout = "".join(pieces)
    counts = Counter(_key(text) for text, _, _ in nodes)
    result = []
    for node in nodes:
        token = _key(node[0])
        index = layout.find(token)
        matched = []
        if token and counts[token] == 1 and index >= 0 and layout.find(token, index + 1) < 0:
            start = bisect_right(starts, index) - 1
            end = bisect_right(starts, index + len(token) - 1)
            if "".join(pieces[start:end]) == token:
                matched = native[start:end]
        result.append(_locate(matched, node))
    scans = [row for row in rows if row[5].startswith("ocr:")]
    return _merge_scans(result, scans)


def _merge_scans(paragraphs: list[Row], scans: list[Row]) -> list[Row]:
    # 插图独占的页面按预览页序回填，防止把上一包的扫描内容追加到最后一包。
    ordered: list[Row] = []
    index = 0
    for paragraph in paragraphs:
        page = paragraph[1]
        while page is not None and index < len(scans) and (scans[index][1] or 0) < page:
            ordered.append(scans[index])
            index += 1
        ordered.append(paragraph)
    ordered.extend(scans[index:])
    return ordered
