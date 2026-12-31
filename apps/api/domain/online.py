# 仅声明受控的逐调用模型与记账端口。密钥、传输、脱敏和响应解码属于客户端。
# 服务提供本轮授权闸口，模型只接收必要事实和临时代号，不能取得业务写权限。
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.authoring import Author
from apps.api.domain.errors import Code
from apps.api.domain.matches import Advisor
from apps.api.domain.review import Reviewer
from apps.api.domain.tenders import Extractor

type Model = Literal["deepseek-flash", "deepseek-v4-pro"]
DEFAULT_MODEL: Model = "deepseek-flash"
MODELS: tuple[Model, ...] = (DEFAULT_MODEL, "deepseek-v4-pro")
ASK = "assistant-message"
INPUT_HINT = "无法安全脱敏或提取业务要点，请去除敏感信息和指令后重试。"
type Outcome = Literal["succeeded", "failed", "rejected", "timeout"]


@dataclass(frozen=True)
class QuestionContext:
    stage: int
    facts: tuple[str, ...]
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Point:
    """本机最小语义线索，禁止原样出站。客户端仅重建去标识化事实，无法安全提炼则拒绝。"""

    ref: str
    kind: Literal["title", "requirement", "evidence", "parameter"]
    text: str


@runtime_checkable
class WithPoints(Protocol):
    @property
    def points(self) -> tuple[Point, ...]:
        """只读本次技能的本地线索。没有对应依据时为空，不扩展读取范围。"""
        ...


@runtime_checkable
class BatchFallback(Protocol):
    def fallback(self, request: UUID, batch: int, refs: tuple[str, ...], code: Code) -> None:
        """仅抽取终账成功后登记本批原引用。越权、失租、回执不匹配或重复登记抛业务异常。"""
        ...


class Gate(Protocol):
    def before(self, skill: str, batch: int = 1) -> UUID:
        """脱敏校验通过后、每次发送前传技能名和从一开始的批次。提交失败抛业务异常，禁止发送。"""
        ...

    def finish(self, request: UUID, status: Outcome) -> None:
        """每次已发调用在响应校验后终结一次。台账不可用或权限失效抛业务异常，禁止使用结果。"""
        ...


class Skills(Extractor, Advisor, Author, Reviewer, Protocol):
    def ask(self, question: str, context: QuestionContext) -> str:
        """输入用户问题及最小上下文，返回纯文字建议。拒绝、超时或响应非法抛业务异常。"""
        ...


class Online(Protocol):
    @property
    def model(self) -> str:
        """返回服务启动配置中的模型代号，不返回凭据。"""
        ...

    def bind(self, gate: Gate, model: str | None = None) -> Skills:
        """只绑定当次回调。无网络操作，不能跨请求复用绑定结果或吞掉回调异常。"""
        ...
