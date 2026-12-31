# 招标抽取的单章模型边界，仅编码枚举线索并校验模拟的结构化返回。
# 不接触原文、凭据和工具，不发送请求，也不替代服务层的授权与出站前审计。
import json
from dataclasses import dataclass
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from apps.api.clients.tender_cues import Cue as Cue
from apps.api.domain.contracts import percentage
from apps.api.domain.errors import BusinessError, Code

MAX_FACTS = 128
MAX_BYTES = 64 * 1024
EXTRACTION_STAGES = (0, 1)


@dataclass(frozen=True, slots=True)
class Suggestion:
    index: int
    cue: Cue
    confidence: str


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class _Candidate(_Strict):
    ref: str
    cue: str
    confidence: str


class _Reply(_Strict):
    candidates: list[_Candidate] = Field(max_length=MAX_FACTS)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    # JSON 同名键按最后一项覆盖会掩盖冲突，必须在转字典前拒绝。
    result = dict(pairs)
    if len(result) != len(pairs):
        raise BusinessError(Code.BAD)
    return result


def _decode(raw: bytes) -> _Reply:
    if type(raw) is not bytes or len(raw) > MAX_BYTES:
        raise BusinessError(Code.BAD)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        return _Reply.model_validate(value)
    except (ValueError, RecursionError):
        raise BusinessError(Code.BAD) from None


@dataclass(frozen=True, slots=True)
class _Chapter:
    facts: tuple[tuple[str, Cue], ...]

    def payload(self) -> bytes:
        """无入参，返回仅含本批临时代号及线索类型的模拟输入，无业务异常。"""
        rows = [{"ref": ref, "cue": cue.value} for ref, cue in self.facts]
        return json.dumps({"facts": rows}, separators=(",", ":")).encode()

    def validate_reply(self, raw: bytes) -> tuple[Suggestion, ...]:
        """将单章模拟返回映射回本批序号，越界、重复、篡改或未知引用整批抛 BAD。"""
        available = {ref: (index, cue) for index, (ref, cue) in enumerate(self.facts)}
        result = []
        for row in _decode(raw).candidates:
            if row.ref not in available:
                raise BusinessError(Code.BAD)
            index, cue = available.pop(row.ref)
            if row.cue != cue.value:
                raise BusinessError(Code.BAD)
            percentage(row.confidence)
            result.append(Suggestion(index, cue, row.confidence))
        return tuple(result)


def prepare_chapter(stage: int, cues: tuple[Cue, ...]) -> _Chapter:
    """输入已授权阶段及单章枚举序列，返回单次匿名映射。阶段或载荷非法抛 STAGE、BAD。"""
    if type(stage) is not int or stage not in EXTRACTION_STAGES:
        raise BusinessError(Code.STAGE)
    if type(cues) is not tuple or not 1 <= len(cues) <= MAX_FACTS:
        raise BusinessError(Code.BAD)
    if any(type(cue) is not Cue for cue in cues):
        raise BusinessError(Code.BAD)
    # 临时代号逐批重建，不能凭相同段序把旧版本或异包结果套到新段落上。
    return _Chapter(tuple((uuid4().hex, cue) for cue in cues))
