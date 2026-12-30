# 按真实编写服务入口核对大纲、正文的变更传播与前置授权。
# 仅替换仓储上下文，不调用数据库、浏览器或技能。
from unittest.mock import Mock

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.workflow import Stage, States, advance, authorize
from apps.api.services.author_state import Context, active


def _context(states: States) -> Context:
    return Mock(spec=Context, states=states)


@pytest.mark.parametrize("number", [3, 4])
def test_confirmed_edit_invalidates_every_later_stage(number: int) -> None:
    before = (Stage.CONFIRMED,) * number + (Stage.OPEN,) + (Stage.LOCKED,) * (5 - number)
    result = active(_context(before), number)
    assert result[:number] == (Stage.CONFIRMED,) * (number - 1) + (Stage.ACTIVE,)
    assert result[number:] == (Stage.REVIEW,) * (6 - number)
    for downstream in range(number + 1, 7):
        with pytest.raises(BusinessError) as exc:
            authorize(result, downstream)
        assert exc.value.code == Code.STAGE
    confirmed = advance(result, number, human=True, ready=True)
    authorize(confirmed, number + 1)
    with pytest.raises(BusinessError) as exc:
        authorize(confirmed, number + 2)
    assert exc.value.code == Code.STAGE


@pytest.mark.parametrize("number", [3, 4])
def test_first_write_and_unchanged_confirmation(number: int) -> None:
    before = (Stage.CONFIRMED,) * (number - 1) + (Stage.OPEN,) + (Stage.LOCKED,) * (6 - number)
    started = active(_context(before), number)
    assert started == before[: number - 1] + (Stage.ACTIVE,) + before[number:]
    assert active(_context(started), number) == started
    confirmed = advance(started, number, human=True, ready=True)
    assert active(_context(confirmed), number, changed=False) == confirmed
