"""原件限额与实际 JSON 请求分开计量，覆盖文档、图片及类型不一致。
只在本机隔离验收显式提交大文件，日常测试仅核验小尺寸容器。
"""

from dataclasses import replace
from struct import pack
from zlib import crc32

import httpx

from tests.m2.materials import PDF, Upload, certificate, scan
from tests.m2.wire import ASSETS, HISTORY, Receipt, denied, read, upload, wait

DOCUMENT_LIMIT = 52_428_800
IMAGE_LIMIT = 20_971_520
PNG_END = 12
CHUNK = 1_048_576
TIMEOUT = 90


def _png(size: int, content: bytes) -> bytes:
    # 在 IEND 前插入带校验值的辅助块，保留 IDAT 和像素，避免以格式异常冒充超限。
    output = bytearray(content[:-PNG_END])
    remaining = size - len(content)
    while remaining:
        length = min(remaining, CHUNK)
        if 0 < remaining - length < PNG_END:
            length -= PNG_END
        if length < PNG_END:
            raise ValueError("图片填充量过小")
        chunk = b"miND" + bytes(length - PNG_END)
        output.extend(pack(">I", length - PNG_END) + chunk + pack(">I", crc32(chunk)))
        remaining -= length
    return bytes(output) + content[-PNG_END:]


def sized(original: Upload, size: int) -> Upload:
    """指定解码长度，构造同页同图文件。未知类型或不合法大小直接失败。"""
    length = size - len(original.body)
    if length < PNG_END:
        raise ValueError("目标大小不足")
    if original.mime == PDF:
        # startxref 前补 PDF 注释，所有对象偏移和交叉引用表位置都不变。
        prefix, suffix = original.body.rsplit(b"startxref", 1)
        body = prefix + b"%" + b" " * (length - 2) + b"\nstartxref" + suffix
    elif original.mime == "image/png":
        body = _png(size, original.body)
    else:
        raise ValueError("未定义此类型的边界样本")
    assert len(body) == size
    return replace(original, body=body)


def _boundary(client: httpx.Client, original: Upload, maximum: int, extra: int) -> None:
    document = sized(original, maximum + extra)
    form = upload(document, "限额验收", category="qualification")
    result = client.post(ASSETS, json=form, timeout=TIMEOUT)
    assert len(result.request.content) > maximum
    if extra:
        denied(result, 413, "FILE_TOO_LARGE")
    else:
        item = read(result, Receipt, 202)
        wait(client, item)


def verify_limits(client: httpx.Client) -> None:
    """通过已认证入口核对真实字节上限和超一字节，拒绝格式不匹配及历史图片。"""
    document, picture = certificate(), scan()
    for original, maximum in ((document, DOCUMENT_LIMIT), (picture, IMAGE_LIMIT)):
        _boundary(client, original, maximum, 1)
        _boundary(client, original, maximum, 0)
    for invalid in (
        replace(document, name="report.txt"),
        replace(document, mime="image/png"),
        replace(document, body=picture.body),
    ):
        form = upload(invalid, "格式验收", category="qualification")
        denied(client.post(ASSETS, json=form), 415, "UNSUPPORTED_FILE")
    form = upload(picture, "禁止历史图片", outcome="submitted")
    denied(client.post(HISTORY, json=form), 415, "UNSUPPORTED_FILE")
