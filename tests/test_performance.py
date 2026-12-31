"""性能计时器在离线门禁内验证最近秩算法与阈值边界。
实际业务计时仅由隔离演练入口触发，不与单元结果混报。
"""

import pytest

from tests.m7.performance import p95


def test_nearest_rank() -> None:
    assert p95([20, *range(1, 20)]) == 19
    assert p95([1, 2, 3]) == 3
    assert p95([0]) == 0


@pytest.mark.parametrize("values", [[], [-1], [1, -1]])
def test_invalid_timings(values: list[int]) -> None:
    with pytest.raises(ValueError):
        p95(values)
