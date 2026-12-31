# 按配套脱敏投标资料和招标行复现业绩、证书、星号以及技术偏离。
# 只读取已脱敏字段，不采信样例附带的结论或模型打分。
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

from apps.api.domain.clauses import build
from apps.api.domain.eligibility import evaluate
from apps.api.domain.library import Entry, FieldValue, Rules
from apps.api.domain.matches import Material, Offer, Parameter
from apps.api.domain.scoring import performance
from apps.api.domain.tenders import Line, Tender

ROOT = Path("sample_data")
SAMPLE = json.loads((ROOT / "bidder_profile_uav_grid_sample.json").read_text(), parse_float=str)
END = date.fromisoformat(SAMPLE["bidder"]["bid_deadline"])


def _entry(identifier: int, category: str, fields: dict[str, str]) -> Entry:
    values = tuple(FieldValue(k, v, "100", 1) for k, v in fields.items())
    return Entry(
        "asset",
        "电磁兼容型式试验报告",
        "application/pdf",
        id=identifier,
        revision=2,
        category=category,
        status="ready",
        fields=values,
        pages=1,
    )


def test_contracts() -> None:
    materials = []
    entries = {}
    for i, row in enumerate(SAMPLE["contracts_performance"], 1):
        materials.append(
            Material(i, 2, "contract", row["signed_date"], str(row["voltage_kv"]), row["scope"])
        )
        pages = {
            k: "1" if row[name] else ""
            for k, name in (
                ("stamp", "has_stamped_pages"),
                ("date", "has_date_page"),
                ("scope", "has_scope_page"),
            )
        }
        entries[i] = _entry(i, "contract", dict(pages, code=row["code"]))
    result = performance(tuple(materials + [materials[0]]), entries, END, Rules())
    assert result.valid == ("PERF-001", "PERF-002", "PERF-003")
    assert result.score == "1.50" and result.score != "2.50"
    assert result.rejected == ("PERF-004", "PERF-005")
    assert result.pending == ("PERF-006",) and "scope" in result.missing


def test_sample_sources() -> None:
    source = (ROOT / "tender_sample_02_uav_grid_desensitized.md").read_text().splitlines()
    lines = tuple(
        Line(str(i), source[i - 1], "第五章", str(i), 1, (0.1, 0.2, 0.9, 0.3), confidence="1")
        for i in (194, 208, 230, 240, 246, 159, 43, 139, 161)
    )
    clauses = tuple(replace(item, confirmed=True) for item in build(1, lines, {}, ("*",)))
    tender = Tender(1, 2, "ready", (), package="all", clauses=clauses)
    cert = next(c for c in SAMPLE["qualifications_and_certs"] if c["code"] == "CERT-004")
    entry = _entry(4, "qualification", {"code": cert["code"], "expires": cert["expire_date"]})
    spec = SAMPLE["proposed_technical_specs"]
    values = tuple(
        Parameter(key, str(spec[field]))
        for key, field in (
            ("powerW", "dock_max_input_power_w"),
            ("windMs", "uav_max_wind_resistance_ms"),
            ("shell", "dock_shell_material"),
        )
    )
    results = evaluate(
        tender, END, Rules(), Offer(parameters=values), (Material(4, 2, "certificate"),), {4: entry}
    )
    found = {r.rule: r for r in results}
    assert found["CERTIFICATE"].risk == "red" and "2026-03-01" in found["CERTIFICATE"].reason
    assert found["STAR_1"].risk == found["STAR_3"].risk == "red"
    assert {"catalog", "screenshot"} <= set(found["STAR_1"].missing)
    assert {"compatLetter", "compatProof"} <= set(found["STAR_3"].missing)
    assert found["POWER"].risk == found["WIND"].risk == "amber"
    assert found["SHELL"].risk == "amber" and "2" in found["SHELL"].reason
    assert all(r.anchor_id in {c.id for c in clauses} for r in results)
