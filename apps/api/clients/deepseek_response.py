# 只解码有界、非流式模型响应和严格 JSON 对象，不尝试补全截断文本。
# 工具调用、错误与候选正文分开校验。注解不进入业务结果，不打开其中的链接。
import json
import re
import zlib
from decimal import Decimal, InvalidOperation
from http.client import HTTPResponse
from typing import Never

from apps.api.domain.errors import BusinessError, Code

MAX_BYTES = 128 * 1024
_FENCE = re.compile(r"```json[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.I | re.S)
_ACTIVE = {"error", "tool_calls", "function_call", "tool_call", "refusal", "tools", "functions"}
_MESSAGE = {"role", "content", "reasoning_content", "annotations"}


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise BusinessError(Code.BAD)
    return result


def _invalid(number: str) -> Never:
    raise BusinessError(Code.BAD)


def decode(raw: bytes) -> dict[str, object]:
    """输入有限 UTF-8 字节，返回单个无重复键对象。非标准数字或非法输入抛 BAD。"""
    if len(raw) > MAX_BYTES:
        raise BusinessError(Code.BAD)
    try:
        value = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_float=Decimal,
            parse_constant=_invalid,
        )
    except (ValueError, InvalidOperation, RecursionError):
        raise BusinessError(Code.BAD) from None
    if type(value) is not dict:
        raise BusinessError(Code.BAD)
    return value


def _unpack(raw: bytes, encoding: str, limit: int) -> bytes:
    if len(raw) > limit:
        raise BusinessError(Code.BAD)
    if encoding == "identity":
        return raw
    if encoding != "gzip":
        raise BusinessError(Code.BAD)
    stream = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        # 不使用无界 flush。单个成员必须在预算内完整消费并验证尾部校验值。
        data = stream.decompress(raw, limit + 1)
    except zlib.error:
        raise BusinessError(Code.BAD) from None
    if len(data) > limit or not stream.eof or stream.unused_data or stream.unconsumed_tail:
        raise BusinessError(Code.BAD)
    return data


def _empty(value: object) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _passive(value: object) -> None:
    if isinstance(value, list):
        for entry in value:
            _passive(entry)
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _ACTIVE and not _empty(item):
                raise BusinessError(Code.BAD)
            _passive(item)


def _content(raw: bytes) -> bytes:
    envelope = decode(raw)
    _passive(envelope)
    choices = envelope.get("choices")
    if type(choices) is not list or len(choices) != 1:
        raise BusinessError(Code.BAD)
    choice = choices[0]
    if type(choice) is not dict or choice.get("finish_reason") != "stop":
        raise BusinessError(Code.BAD)
    message = choice.get("message")
    if type(message) is not dict or message.get("role") != "assistant":
        raise BusinessError(Code.BAD)
    if any(not _empty(v) for k, v in message.items() if k not in _MESSAGE):
        raise BusinessError(Code.BAD)
    notes = message.get("annotations")
    if notes is not None and (
        not isinstance(notes, list) or not all(isinstance(n, dict) for n in notes)
    ):
        raise BusinessError(Code.BAD)
    text = message.get("content")
    if not isinstance(text, str) or not text.strip():
        raise BusinessError(Code.BAD)
    text = text.strip()
    match = _FENCE.fullmatch(text)
    return (match[1].strip() if match else text).encode("utf-8")


def content(response: HTTPResponse, limit: int) -> bytes:
    """读取成功响应并返回待技能校验的内容。多重编码、长度异常或非法封套抛 BAD。"""
    encodings = response.headers.get_all("Content-Encoding", ["identity"])
    lengths = response.headers.get_all("Content-Length", [])
    if response.headers.get_content_type() != "application/json" or len(encodings) != 1:
        raise BusinessError(Code.BAD)
    size = response.length
    if lengths and (len(lengths) != 1 or size is None or size > limit):
        raise BusinessError(Code.BAD)
    raw = response.read(limit + 1)
    if size is not None and len(raw) != size:
        raise BusinessError(Code.BAD)
    return _content(_unpack(raw, encodings[0].strip().lower(), limit))
