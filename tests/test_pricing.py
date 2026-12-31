# 按脱敏主样本独立复核七行报价及边界，所有原始小数保留十进制文本。
# 不读取客户报价，不调用模型或外部服务。
import json
from dataclasses import replace
from pathlib import Path

import pytest

from apps.api.domain.errors import BusinessError, SheetError
from apps.api.domain.matches import Offer, Price
from apps.api.domain.pricing import benchmark, omission, threshold, totals, trial
from apps.api.services.imports import merge


def test_sample() -> None:
    sample = Path("sample_data/bidder_profile_uav_grid_sample.json")
    pricing = json.loads(sample.read_text(), parse_float=str)["proposed_commercial_pricing"]
    rows = tuple(
        Price(x["item"], str(x["qty"]), x["unit_price_wan"], "item" if i else "whole")
        for i, x in enumerate(pricing["line_items_summary"])
    )
    parts = pricing["parts_to_whole_ratio_sample"]["single_fixed_dock_disassembled_parts_sum_wan"]
    view = totals(Offer((*rows, Price("配件", "1", parts, "part"))), "488.00")
    assert view.subtotalsWan == (
        "230.00",
        "54.00",
        "68.00",
        "18.00",
        "7.00",
        "45.00",
        "40.00",
        "52.44",
    )
    assert view.totalWan == "462.00" and view.ratio == "1.14"
    assert threshold(view, "95") == "green"
    demo = trial(view.totalWan, "472")
    assert demo.deviationPct == "-2.12" and demo.score == "36.06" and demo.hypothetical
    assert threshold(replace(view, totalWan="488.00"), "95") == "amber"
    assert threshold(replace(view, totalWan="488.01"), "95") == "red"


@pytest.mark.parametrize(
    ("count", "expected"),
    [(5, "24.000000"), (6, "10.000000"), (10, "10.000000"), (11, "10.000000")],
)
def test_trim(count: int, expected: str) -> None:
    assert benchmark(("1", *("10" for _ in range(count - 2)), "89")) == expected
    if count == 11:
        assert benchmark(("1", "2", *("10" for _ in range(7)), "80", "90")) == expected


def test_boundaries() -> None:
    assert trial("100", "100").score == "35.00"
    assert trial("50", "100").score == "45.00"
    assert trial("125", "100").score == "25.00"
    assert omission("100", "15") == "red" and omission("100", "14.99") == "amber"
    with pytest.raises(BusinessError):
        trial("100", "0")
    view = totals(
        Offer((Price("整机", "1", "0", "whole"), Price("小件", "1", "1.005", "part"))), None
    )
    assert view.ratio is None and view.roundingRequired and view.partsWan == "1.01"


@pytest.mark.parametrize("value", ["1e4", "-1", "1.00001", "NaN", "10000000000", ""])
def test_invalid_amount(value: str) -> None:
    with pytest.raises(BusinessError):
        totals(Offer((Price("甲", "1", value),)), None)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("0", "人民币零元整"),
        ("0.01", "人民币壹佰元整"),
        ("462", "人民币肆佰陆拾贰万元整"),
        ("100.01", "人民币壹佰万零壹佰元整"),
        ("10000.00", "人民币壹亿元整"),
        ("100010001.01", "人民币壹兆零壹亿零壹万零壹佰元整"),
    ],
)
def test_uppercase(amount: str, expected: str) -> None:
    view = totals(Offer((Price("服务", "1", amount),)), None)
    assert view.rmb_upper == expected


def test_import_is_atomic() -> None:
    before = Offer((Price("已保存", "1", "100"),))
    header = ("itemName", "qty", "unitPriceWan", "role")
    with pytest.raises(SheetError) as failure:
        merge(before, "prices", (header, ("甲", "2", "10", "item"), ("乙", "1", "8e2", "item")))
    assert (failure.value.row, failure.value.field) == (3, "unitPriceWan")
    assert totals(before, None).totalWan == "100.00"
    with pytest.raises(SheetError) as duplicate:
        merge(before, "parameters", (("key", "value"), ("powerW", "10"), ("powerW", "20")))
    assert (duplicate.value.row, duplicate.value.field) == (3, "key")
