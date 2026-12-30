# 复用已验证的 Office 镜像。所有文档仅通过标准输入与容器内临时盘传递。
# 固定命令无业务参数，禁网、禁日志、无宿主挂载。只返回转换原始字节或安全错误。
import json
import subprocess
from typing import Literal
from uuid import uuid4

from apps.api.clients.documents.ocr import (
    _ENV,
    _RUNTIME,
    _SERIAL,
    OFFICE_SECONDS,
    TENDER,
    _command,
    _local_runtime,
)
from apps.api.clients.documents.parse import MAX_PAGES, TYPES
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Original

LIMIT = 52428800
# 强制无损嵌图以便逐像素复验。原件在容器内转换或光栅化，外部不打开用户文件。
_SCRIPT = r"""
import json, os, sys, subprocess
from pathlib import Path
out=os.dup(1)
with open(os.devnull,'wb') as sink:
    os.dup2(sink.fileno(),1)
    os.dup2(sink.fileno(),2)
sys.path[:0]=['/opt','/opt/tender','/opt/ocr/site']
import pymupdf, render, worker
data=sys.stdin.buffer.read(52428800+1024)
if sys.argv[1]=='pdf':
    source=Path('/tmp/source.docx')
    source.write_bytes(data)
    export='pdf:writer_pdf_Export:{"UseLosslessCompression":{"type":"boolean","value":"true"},"ReduceImageResolution":{"type":"boolean","value":"false"}}'
    subprocess.run(['libreoffice','-env:UserInstallation=file:///tmp/office',
        '--headless','--nologo','--norestore','--nofirststartwizard',
        '--convert-to',export,'--outdir','/tmp',str(source)],check=True,timeout=165,
        stdin=subprocess.DEVNULL)
    result=source.with_suffix('.pdf').read_bytes()
else:
    head,_,data=data.partition(b'\n')
    fmt,number,_=json.loads(head)
    if fmt=='docx':
        fmt,data='pdf',worker._convert(data)
    with pymupdf.open(stream=data,filetype=fmt) as doc:
        if doc.needs_pass or not 1<=number<=doc.page_count<=2000:
            raise ValueError
        result=render._raster(doc[number-1])
if len(result)>52428800:
    raise ValueError
with os.fdopen(out,'wb') as pipe:
    pipe.write(result)
"""


def _process(data: bytes, mode: Literal["pdf", "image"]) -> bytes:
    name = "bid-layout-" + uuid4().hex
    command = _command(name, TENDER, mode)
    command[-2:] = ["-c", _SCRIPT, mode]
    try:
        with _SERIAL:
            _local_runtime()
            return subprocess.run(
                command,
                input=data,
                capture_output=True,
                env=_ENV,
                timeout=OFFICE_SECONDS,
                check=True,
            ).stdout
    except subprocess.TimeoutExpired:
        subprocess.run(
            [*_RUNTIME, "rm", "--force", "--volumes", name],
            capture_output=True,
            env=_ENV,
            timeout=10,
            check=False,
        )
        raise BusinessError(Code.OFFLINE) from None
    except (OSError, subprocess.SubprocessError):
        raise BusinessError(Code.OFFLINE) from None


def convert(data: bytes) -> bytes:
    """输入已装配的 DOCX 字节，返回实际 PDF。格式或引擎出错拒绝。"""
    if not data.startswith(b"PK\x03\x04") or len(data) > LIMIT:
        raise BusinessError(Code.BAD)
    result = _process(data, "pdf")
    if not result.startswith(b"%PDF-"):
        raise BusinessError(Code.OFFLINE)
    return result


def raster(original: Original) -> bytes:
    """按授权原件与页码生成无损 RGB 扫描页，非法引用或无法解码时拒绝。"""
    if not 1 <= original.ref.page <= MAX_PAGES:
        raise BusinessError(Code.BAD)
    if original.mime not in TYPES or len(original.content) > LIMIT:
        raise BusinessError(Code.BAD)
    fmt, magic, _ = TYPES[original.mime]
    if not original.content.startswith(magic):
        raise BusinessError(Code.BAD)
    message = json.dumps([fmt, original.ref.page, ""]).encode() + b"\n" + original.content
    result = _process(message, "image")
    if not result.startswith(b"\x89PNG"):
        raise BusinessError(Code.OFFLINE)
    return result
