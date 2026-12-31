"""独立以真实 UTF-8 请求大小、条数和顺序校验切批。
长样例用扩展区汉字增加字节数，不改阈值或伪造序列化长度。
"""

import json

import pytest

from apps.api.clients import deepseek_wire
from tests.deepseek_stub import Ledger, deepseek_stub
from tests.trial.batch_variants import weight
from tests.trial.ledger import verify_fields
from tests.trial.test_guard_batches import _deny, _line

_BUDGET = 104 * 1024


@pytest.mark.parametrize("wide", (False, True))
def test_independent_limits(monkeypatch: pytest.MonkeyPatch, wide: bool) -> None:
    monkeypatch.setattr(deepseek_wire, "official", _deny)
    prefix = "技术参数" + ("故障响应时间" * 47 + "𠀀" * 222 if wide else "须防潮")
    texts = [prefix + f"第{i:02}项" for i in range(1, 41 if wide else 42)]
    lines = tuple(_line(i, text) for i, text in enumerate(texts, 1))
    sizes: list[int] = []
    weights: list[int] = []
    count = 0

    def verify(raw: bytes) -> bool:
        nonlocal count
        assert len(raw) <= 128 * 1024
        packet = json.loads(json.loads(raw)["messages"][1]["content"])
        verify_fields(packet["skill"], packet["data"])
        facts = packet["data"]["facts"]
        sizes.append(len(facts))
        for fact in facts:
            assert fact["sentence"] == texts[count]
            weights.append(weight(fact))
            count += 1
        assert sum(weights[-len(facts) :]) <= _BUDGET
        return True

    with deepseek_stub() as stub:
        stub.inspect = verify
        gate = Ledger(stub)
        stub.client.bind(gate).extract(lines)
        assert count == len(lines) and sizes == ([36, 4] if wide else [40, 1])
        assert (sum(weights[: sizes[0] + 1]) > _BUDGET) is wide
        assert stub.authenticated == stub.attempts == 2
        assert [batch for _, _, batch in gate.started] == [1, 2]
        assert [(key, "succeeded") for key, _, _ in gate.started] == gate.finished
