"""真实配置解析与回环 HTTP 的交界。仅注入临时映射，禁止模型探活。
服务端默认、组织选择及每次绑定必须分别处理，不能改变已有调用的型号。
"""

from types import MappingProxyType
from unittest.mock import patch

import pytest

from apps.api.clients.deepseek import DeepSeek
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import QuestionContext
from tests.deepseek_stub import Ledger, deepseek_stub

FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
KEY = "DEEPSEEK_API_KEY"
BASE = "DEEPSEEK_BASE_URL"
MODEL = "DEEPSEEK_MODEL"
QUESTION = "需要核对哪些条款？"
FACTS = ("state:in_progress", "clauses:12", "confirmed:8", "critical:2")


def test_mapping_is_explicit_and_read_only() -> None:
    """隔离替换整个配置映射，缺省使用受控环境，空映射与空白凭据均离线。"""
    controlled = {KEY: "trial-only", MODEL: PRO}
    with patch("apps.api.clients.deepseek.os") as process:
        process.environ = MappingProxyType(controlled)
        instance = DeepSeek.from_env()
        assert instance and instance.model == DeepSeek.default_model() == PRO
        assert DeepSeek.from_env({}) is None
        assert DeepSeek.from_env({KEY: "  "}) is None
        assert DeepSeek.default_model({}) == DeepSeek.default_model({MODEL: ""}) == FLASH
        assert DeepSeek.default_model({MODEL: PRO}) == PRO
        assert DeepSeek.from_env({MODEL: PRO}) is None
        assert process.environ == controlled


@pytest.mark.parametrize(
    "field,value",
    [
        (BASE, "http://api.deepseek.com"),
        (BASE, "https://api.deepseek.com/v2"),
        (BASE, "https://api.deepseek.com.example.invalid"),
        (BASE, "https://api.deepseek.com?x=1"),
        (MODEL, "deepseek-chat"),
        (MODEL, " " + PRO),
        (MODEL, FLASH + " "),
        (KEY, "trial bad"),
    ],
)
def test_invalid_configuration(field: str, value: str) -> None:
    """错误配置在构造时失败，不建立连接。"""
    config = MappingProxyType({KEY: "trial-only", field: value})
    with pytest.raises(BusinessError) as error:
        DeepSeek.from_env(config)
    assert error.value.code == Code.BAD


@pytest.mark.parametrize("suffix", ["", "/", "/v1", "/v1/"])
@pytest.mark.parametrize("model", [None, PRO])
def test_frozen_models(suffix: str, model: str | None) -> None:
    """两个绑定交替使用，在替身端核验实际型号、路径、认证和按次结束。"""
    default = model or FLASH
    alternate = FLASH if model else PRO
    context = QuestionContext(1, FACTS, ("s1",))
    with deepseek_stub(model=model, base="https://api.deepseek.com" + suffix) as stub:
        ledger = Ledger(stub)
        original = stub.client.bind(ledger)
        selected = stub.client.bind(ledger, model=alternate)
        for agent in (original, selected, original):
            assert agent.ask(QUESTION, context)
        path = suffix.rstrip("/") + "/chat/completions"
        assert stub.paths == [path] * 3
        assert stub.requests == [("assistant-message", m) for m in (default, alternate, default)]
        assert stub.authenticated == stub.attempts == len(ledger.finished) == 3
        assert ledger.finished == [(key, "succeeded") for key, _, _ in ledger.started]
