"""冻结 F7 配套样本的独立预期，固定财务精度和报价截尾边界。
只核对测试输入和手算结果。生产结果由同一组预标另行验收。
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest

from tests.m3.materials import OPEN
from tests.m4.materials import BENCHMARKS, OFFERS, profile, quote_rows, tender


def test_qualification_is_not_a_second_bonus() -> None:
    sample = profile()
    cutoff = sample.bidder.bid_deadline
    assert cutoff == date(2026, 5, 6)
    cert = next(c for c in sample.qualifications_and_certs if c.code == "CERT-004")
    assert cert.expire_date == date(2026, 3, 1) < cutoff
    contracts = {item.code: item for item in sample.contracts_performance}
    assert len(contracts) == 6
    assert contracts["PERF-004"].voltage_kv == 10
    assert contracts["PERF-005"].signed_date.year == 2022
    assert not contracts["PERF-006"].has_scope_page
    qualifying = {
        key
        for key, item in contracts.items()
        if item.voltage_kv >= 35
        and date(2023, 1, 1) <= item.signed_date <= cutoff
        and item.has_scope_page
        and item.has_stamped_pages
        and item.has_date_page
    }
    assert qualifying == {"PERF-001", "PERF-002", "PERF-003"}
    score = 1 + (len(qualifying) - 2) * Decimal("0.5")
    assert score == Decimal("1.5") and score != Decimal("2.5")


def test_hard_requirements_and_negative_deviations() -> None:
    sample = profile()
    stars = sample.mandatory_star_clause_readiness
    database = stars.star_1_xinchuang.database_software
    assert not database.in_itsec_or_nsstec_catalog and not database.screenshot_attached
    legacy = stars.star_3_legacy_monitor_compat
    assert (
        not legacy.compat_test_proof_attached and not legacy.prescribed_commitment_letter_attached
    )
    technical = sample.proposed_technical_specs
    assert technical.dock_max_input_power_w == 750 > 700
    assert technical.uav_max_wind_resistance_ms == 11 < 12
    assert "无铝合金" in technical.dock_shell_material


def test_parts_are_not_added_to_the_seven_lines() -> None:
    rows = quote_rows()
    amounts = tuple(Decimal(qty) * Decimal(unit) for _, qty, unit, role in rows if role != "part")
    assert amounts == tuple(map(Decimal, (230, 54, 68, 18, 7, 45, 40)))
    assert sum(amounts) == Decimal("462") < Decimal("488")
    assert rows[0][3] == "whole" and rows[-1][3] == "part"
    assert Decimal(rows[-1][2]) / Decimal(rows[0][2]) == Decimal("1.14")
    deviation = (Decimal("462") / Decimal("472") - 1) * 100
    assert deviation.quantize(Decimal("0.01")) == Decimal("-2.12")
    assert (35 - deviation / 2).quantize(Decimal("0.01")) == Decimal("36.06")
    assert Decimal("462") * Decimal("0.15") == Decimal("69.30")


@pytest.mark.parametrize(("size", "trim", "expected"), BENCHMARKS)
def test_unsorted_reference_offers(size: int, trim: int, expected: str) -> None:
    subset = OFFERS[:size]
    kept = sorted(Decimal(v) for v in subset)[trim : size - trim]
    mean = sum(kept, Decimal(0)) / len(kept)
    assert str(mean.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)) == expected


def test_deviation_is_rounded_only_for_display() -> None:
    pct = (Decimal("462") / Decimal("462.03") - 1) * 100
    cents = Decimal("0.01")
    display = pct.quantize(cents, rounding=ROUND_HALF_UP)
    assert display == Decimal("-0.01")
    assert (35 - pct / 2).quantize(cents, rounding=ROUND_HALF_UP) == Decimal("35.00")
    assert (35 - display / 2).quantize(cents, rounding=ROUND_HALF_UP) == Decimal("35.01")


def test_each_package_owns_its_limit() -> None:
    with OPEN(stream=tender().body, filetype="pdf") as doc:
        pages = ["".join(page.get_text().split()) for page in doc]
    assert len(pages) == 3
    assert "35kV2项" in pages[0] and "电磁兼容型式试验报告" in pages[0]
    assert "488万元" in pages[1] and "165万元" not in pages[1]
    assert "165万元" in pages[2] and "488万元" not in pages[2]
