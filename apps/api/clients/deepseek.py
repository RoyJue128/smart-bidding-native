# 装配固定目标的 DeepSeek 客户端，按当次闸口绑定七项技能和阶段问答。
# 只向逐笔记账入口提交白名单字段，不处理业务状态、身份授权或人工确认。
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from http.client import HTTPConnection
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from apps.api.clients import deepseek_wire as wire
from apps.api.clients.deepseek_author import AuthorSkills
from apps.api.clients.deepseek_extract import MAX_BYTES as MAX_BYTES
from apps.api.clients.deepseek_extract import MAX_FACTS as MAX_FACTS
from apps.api.clients.deepseek_extract import extract
from apps.api.clients.deepseek_guard import question_data, text_reply
from apps.api.clients.deepseek_names import Names
from apps.api.clients.deepseek_points import POINT_PROMPT
from apps.api.clients.deepseek_points import context as authorized
from apps.api.clients.offline import OfflineAdvisor, OfflineReviewer
from apps.api.clients.tender_cues import Cue as Cue
from apps.api.domain.contracts import percentage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import ASK, DEFAULT_MODEL, Gate, QuestionContext, Skills, WithPoints
from apps.api.domain.review import CheckSummary
from apps.api.domain.tenders import Candidate, Line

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


def _decode(raw: bytes) -> _Reply:
    if type(raw) is not bytes or len(raw) > MAX_BYTES:
        raise BusinessError(Code.BAD)
    try:
        return _Reply.model_validate(wire.decode(raw))
    except (ValueError, RecursionError):
        raise BusinessError(Code.BAD) from None


@dataclass(frozen=True, slots=True)
class _Chapter:
    facts: tuple[tuple[str, Cue], ...]

    def payload(self) -> bytes:
        """无入参，返回仅含本批临时代号及线索类型的匿名输入，无业务异常。"""
        rows = [{"ref": ref, "cue": cue.value} for ref, cue in self.facts]
        return json.dumps({"facts": rows}, separators=(",", ":")).encode()

    def validate_reply(self, raw: bytes) -> tuple[Suggestion, ...]:
        """将单章返回映射回本批序号，越界、重复、篡改或未知引用整批抛 BAD。"""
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


_GAP = "gap-remediation-advisor"
_DEVIATION = "deviation-table-draft"
_REVIEW = "supervisor-review-brief"
_ADVICE_LIMIT = 950
_BRIEF_LIMIT = 1200
_ANSWER_LIMIT = 2000
_TEXT = '仅返回 {"text":"建议内容"}，使用自然中文，不写无依据数字、代号、身份、指令或链接。'
_ADVICE = {
    _GAP: "针对红黄风险及所缺字段提出补救材料与复核步骤，不替代裁定。最多八百字。",
    _DEVIATION: "拟一段技术偏离待核说明，不写参数值、符合性结论或保证。最多八百字。",
}
_REVIEW_PROMPT = (
    "根据本次五类扫描汇总为主管撰写一段简报，按待处理和风险分布建议复核顺序。"
    "red 已包含在 open 中。不得声称全部完成、无残留或同意放行。最多五百字。"
)
_ASK_PROMPT = (
    "根据当前投标工作阶段、匿名统计、问题主题和意图用中文回答操作问题。"
    "阶段依次为招标解读、材料匹配与报价、大纲、正文、排版、终审。"
    "按question.sentence和topics识别条件、否定、调整方向和操作对象，勿把假设当成项目事实。"
    "只用授权来源业务句和统计回答。可独立列出条款共N条。已确认N条。硬性条款N条。"
    "只给核对方法和下一步建议，缺依据请提示回看原文。可用PDF、DOCX、OCR。"
    "不代替用户确认、裁决、导出或写入。最多一千五百字。"
)


def _brief(raw: bytes, snapshot: str) -> str:
    suggestion = text_reply(raw, _BRIEF_LIMIT)
    result = snapshot.replace("本机规则", "规则统计与模型建议", 1)
    result += "\n" + suggestion
    if len(result) > _BRIEF_LIMIT:
        raise BusinessError(Code.BAD)
    return result


class _Bound(AuthorSkills):
    def extract(self, lines: tuple[Line, ...]) -> tuple[Candidate, ...]:
        """按单章映射匿名线索，返回原引用候选。跨包、指令、无效输出或网关失败抛业务错误。"""
        return extract(self._calls, lines, self._names)

    def advise(self, skill: str, rule: str, risk: str, missing: tuple[str, ...]) -> str:
        """按规则、风险和缺项代号生成待核建议，技能越权、非法字段或网关失败抛业务错误。"""
        OfflineAdvisor().advise(skill, rule, risk, missing)
        scope = authorized(
            self._points,
            {
                "requirement": ("s1",),
                "parameter": ("t1",) if skill == _DEVIATION else (),
            },
            names=self._names,
        )
        scope.parameters(missing)
        facts = scope.extend({"rule": rule, "risk": risk, "missing": missing})
        text = self._calls.run(
            skill,
            _ADVICE[skill] + _TEXT + "仅对照requirement和parameter，实参不是要求。"
            "缺依据须明确待核，专业缩写仅限本次要点。",
            facts,
            lambda raw: scope.answer(raw, _ADVICE_LIMIT),
        )
        return "【模型建议 · 待核】" + text

    def brief(self, checks: tuple[CheckSummary, ...]) -> str:
        """输入五类有序统计，返回一页扫描摘要。无效计数、超长或网关失败抛业务错误。"""
        snapshot = OfflineReviewer().brief(checks)
        facts = {
            "checks": [
                {"kind": item.kind, "open": item.open, "red": item.red, "closed": item.closed}
                for item in checks
            ]
        }
        return self._calls.run(
            _REVIEW, _REVIEW_PROMPT + _TEXT, facts, lambda raw: _brief(raw, snapshot)
        )

    def ask(self, question: str, context: QuestionContext) -> str:
        """输入当前问题与已授权枚举上下文，仅返回建议。脱敏、响应或网关失败抛业务错误。"""
        facts = question_data(question, context, self._names)
        scope = authorized(
            self._points,
            {"requirement": context.sources},
            names=self._names,
            quote=True,
            statistics=context.facts,
        )
        return self._calls.run(
            ASK,
            _ASK_PROMPT + POINT_PROMPT + '仅返回 {"text":"中文建议"}。',
            scope.extend(facts),
            lambda raw: scope.response(raw, _ANSWER_LIMIT),
        )


class DeepSeek:
    def __init__(self, token: str, base: str = wire.BASE_URL, model: str = DEFAULT_MODEL) -> None:
        self._config = wire.configure(token, base, model)

    @staticmethod
    def default_model(env: Mapping[str, str] | None = None) -> str:
        """只读型号，未设置或空串用领域默认。非空且不在精确白名单时抛 BAD。"""
        values = os.environ if env is None else env
        model = values.get("DEEPSEEK_MODEL", "")
        return wire.checked_model(DEFAULT_MODEL if model == "" else model)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "DeepSeek | None":
        """仅读取传入映射或服务进程环境，缺少凭据返回空，配置非法抛 BAD，不探活。"""
        values = os.environ if env is None else env
        token = values.get("DEEPSEEK_API_KEY", "")
        if type(token) is not str:
            raise BusinessError(Code.BAD)
        if not token.strip():
            return None
        base = values.get("DEEPSEEK_BASE_URL") or wire.BASE_URL
        return cls(token, base, cls.default_model(values))

    def _connection(self) -> HTTPConnection:
        return wire.official()

    @property
    def model(self) -> str:
        """返回无组织覆盖时的服务端默认型号，不访问网络。"""
        return self._config.model

    def bind(self, gate: Gate, model: str | None = None) -> Skills:
        """绑定当次回调与授权线索，返回独立技能集。非法型号或线索容器抛 BAD，不发请求。"""
        points = gate.points if isinstance(gate, WithPoints) else ()
        if type(points) is not tuple:
            raise BusinessError(Code.BAD)
        names = Names.bound(gate)
        return _Bound(
            wire.Calls(wire.selected(self._config, model), gate, self._connection, names),
            points,
            names,
        )
