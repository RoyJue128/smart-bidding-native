# 参数仅允许已批准的四类，边界按原型精确断言。
# 不在测试中修改部署配置或执行真实任务。
from dataclasses import replace

import pytest

from apps.api.domain.contracts import check_rules
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import Rules


def test_rules_boundaries() -> None:
    default = Rules()
    assert default.cert_warn_days == 60 and default.limit_warn_pct == "95"
    for days in (1, 730):
        for pct in ("50", "99.99", "100.00"):
            check_rules(replace(default, cert_warn_days=days, limit_warn_pct=pct))


@pytest.mark.parametrize("days", [0, -1, 731, True])
def test_days(days: int) -> None:
    with pytest.raises(BusinessError):
        check_rules(replace(Rules(), cert_warn_days=days))


@pytest.mark.parametrize("pct", ["49.99", "100.01", "NaN", "inf", "5e1", "50.001", "99%"])
def test_ratio(pct: str) -> None:
    with pytest.raises(BusinessError):
        check_rules(replace(Rules(), limit_warn_pct=pct))


def test_choices() -> None:
    for rules in (
        Rules(star_symbols=()),
        Rules(star_symbols=("＊",)),
        Rules(star_symbols=("*", "*")),
        Rules(required_contract_pages=()),
        Rules(required_contract_pages=("stamp", "any")),
    ):
        with pytest.raises(BusinessError):
            check_rules(rules)
