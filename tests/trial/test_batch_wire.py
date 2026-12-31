"""六表回退标记必须兼容旧数据并独立触发人工复核。
禁止用风险颜色、置信度或强制类型转换代替接口约束。
"""

import pytest
from pydantic import ValidationError

from tests.m2.wire import Public
from tests.m4.wire import Finding
from tests.m5.wire import Chapter, Outline
from tests.m7.wire import Page
from tests.trial.test_guard_contract import _row


def test_fallback_flag() -> None:
    assert _row().model_dump()["fallback"] is False and not _row().manual
    assert not _row(fallback=False).manual
    row = _row(fallback=True)
    assert row.manual and not row.isolated
    assert _row(fallback=False, isolated=True).manual


@pytest.mark.parametrize("value", (0, 1, "true", "false", None))
def test_bad_fallback(value: object) -> None:
    with pytest.raises(ValidationError):
        _row(fallback=value)


def test_forbid_extra() -> None:
    with pytest.raises(ValidationError):
        _row(fallback=True, reason="unknown")


@pytest.mark.parametrize("schema", (Finding, Outline, Chapter, Page))
def test_strict_result_flags(schema: type[Public]) -> None:
    """逐一核对回退字段本身的校验错误，其他必填字段的缺失不能冒充拒绝。"""
    assert schema.model_fields["fallback"].default is False
    for value in (True, False, None, 0, 1, "true", "false"):
        with pytest.raises(ValidationError) as error:
            schema.model_validate({"fallback": value, "unknown": True})
        reasons = {e["loc"]: e["type"] for e in error.value.errors(include_input=False)}
        assert reasons[("unknown",)] == "extra_forbidden"
        assert reasons.get(("fallback",)) == (None if type(value) is bool else "bool_type")
