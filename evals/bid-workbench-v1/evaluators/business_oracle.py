"""Suite C: Deterministic business oracle & mutation self-tests (zero business code imports)."""
from __future__ import annotations

import copy
from decimal import Decimal
from pathlib import Path
from typing import Any

from . import EvalResult, load_json
from .deterministic_calc import (
    calc_benchmark_price,
    calc_price_score,
    check_zero_char_diff,
    classify_cert_risk,
    quantize_decimal,
    to_rmb_uppercase,
)
from .output_grader import verify_blackbox_output
from .report_renderer import render_acceptance_report


def _eval_main_sample_oracle(repo_root: Path, golden: dict[str, Any]) -> EvalResult:
    profile = load_json(repo_root / "sample_data/bidder_profile_uav_grid_sample.json")
    main_g = golden["main_sample"]
    deadline = profile["bidder"]["bid_deadline"]
    failures: list[str] = []

    for cert in profile["qualifications_and_certs"]:
        actual_risk = classify_cert_risk(cert["expire_date"], deadline, warn_days=60)
        exp_risk = main_g["expected_cert_results"][cert["code"]]["risk_level"]
        if actual_risk != exp_risk:
            failures.append(f"{cert['code']}: got {actual_risk}, expected {exp_risk}")

    valid_perf: list[str] = []
    missing_page_perf: list[str] = []
    for item in profile["contracts_performance"]:
        has_all_pages = item["has_stamped_pages"] and item["has_date_page"] and item["has_scope_page"]
        if not has_all_pages:
            missing_page_perf.append(item["code"])
        in_window = "2023-01-01" <= item["signed_date"] <= deadline
        is_sales = "巡检服务" not in item["scope"]
        if item["voltage_kv"] >= 35 and in_window and has_all_pages and is_sales:
            valid_perf.append(item["code"])

    score = Decimal("0.00")
    if len(valid_perf) >= 2:
        score = min(Decimal("5.00"), Decimal("1.00") + Decimal(len(valid_perf) - 2) * Decimal("0.50"))
    if valid_perf != main_g["expected_performance"]["valid_codes"]:
        failures.append(f"valid_perf mismatch: {valid_perf}")
    if missing_page_perf != main_g["expected_performance"]["warning_missing_pages_codes"]:
        failures.append(f"missing_page_perf mismatch: {missing_page_perf}")
    if score != Decimal(main_g["expected_performance"]["expected_score"]):
        failures.append(f"perf score mismatch: {score}")

    line_sum = sum(
        Decimal(str(r["qty"])) * Decimal(str(r["unit_price_wan"]))
        for r in profile["proposed_commercial_pricing"]["line_items_summary"]
    )
    if quantize_decimal(line_sum, "0.01") != Decimal(main_g["expected_pricing"]["total_bid_price_wan"]):
        failures.append(f"pricing sum mismatch: {line_sum}")

    ratio_info = profile["proposed_commercial_pricing"]["parts_to_whole_ratio_sample"]
    ratio = quantize_decimal(
        Decimal(str(ratio_info["single_fixed_dock_disassembled_parts_sum_wan"]))
        / Decimal(str(ratio_info["single_fixed_dock_unit_price_wan"])),
        "0.01",
    )
    if ratio != Decimal(main_g["expected_pricing"]["parts_to_whole_ratio"]):
        failures.append(f"parts ratio mismatch: {ratio}")

    passed = len(failures) == 0
    evidence = (
        "主样本 CERT-004 红、PERF 1.50 分（非 2.50）、PERF-006 缺页、462 万与零整比 1.14 全部核验"
        if passed
        else "; ".join(failures)
    )
    return EvalResult(
        "ORA-01", "oracle", "M4", "主样本确定性基准核对（F7 核心陷阱）", passed, evidence,
        priority="P0", related_req="F7",
    )


def _eval_smoke_sample_oracle(repo_root: Path, golden: dict[str, Any]) -> EvalResult:
    smoke = load_json(repo_root / "sample_data/company_qualifications_sample.json")
    smoke_g = golden["smoke_sample"]
    ref = smoke["check_reference_date"]
    failures: list[str] = []

    for q in smoke["qualifications"]:
        actual = classify_cert_risk(q["expire_date"], ref, warn_days=smoke_g["default_warn_days"])
        exp = smoke_g["expected_cert_results"][q["code"]]["risk_level"]
        if actual != exp:
            failures.append(f"{q['code']}: got {actual}, expected {exp}")

    valid_cases = [
        c["code"]
        for c in smoke["case_studies"]
        if c["accepted"]
        and c["signed_date"] >= "2024-01-01"
        and Decimal(str(c["contract_amount_wan"])) >= Decimal("150")
    ]
    if valid_cases != smoke_g["expected_valid_cases"]:
        failures.append(f"smoke valid_cases mismatch: {valid_cases}")

    passed = len(failures) == 0
    evidence = (
        "轻量样本 QUAL-003 红、QUAL-002 黄(44天临期)、QUAL-001/004 与 CASE-001/002 绿全部核验"
        if passed
        else "; ".join(failures)
    )
    return EvalResult(
        "ORA-02", "oracle", "M4", "轻量样本冒烟基准核对", passed, evidence,
        priority="P1", related_req="F7",
    )


def _eval_pricing_and_rmb_boundaries(golden: dict[str, Any]) -> EvalResult:
    failures: list[str] = []
    for case in golden["benchmark_price_boundaries"]:
        got = calc_benchmark_price(case["bids_wan"])
        if str(got) != case["expected_benchmark_wan"]:
            failures.append(f"{case['case_id']}: got {got}, exp {case['expected_benchmark_wan']}")

    for case in golden["price_score_boundaries"]:
        got = calc_price_score(case["bid_wan"], case["benchmark_wan"])
        if str(got) != case["expected_score"]:
            failures.append(f"{case['case_id']}: got {got}, exp {case['expected_score']}")

    for case in golden["limit_and_omission_boundaries"]["bid_limit_cases"]:
        if (Decimal(case["bid_wan"]) > Decimal(case["limit_wan"])) is not case["expected_over_limit"]:
            failures.append(f"limit case failed: {case}")

    for case in golden["limit_and_omission_boundaries"]["omission_ratio_cases"]:
        disq = (Decimal(case["omitted_wan"]) / Decimal(case["total_wan"])) >= Decimal("0.15")
        if disq is not case["expected_disqualified"]:
            failures.append(f"omission case failed: {case}")

    for case in golden["rmb_uppercase_cases"]:
        got = to_rmb_uppercase(case["amount_yuan"])
        if got != case["expected"]:
            failures.append(f"rmb {case['amount_yuan']}: got {got}, exp {case['expected']}")

    passed = len(failures) == 0
    evidence = (
        "基准价截尾(n=5/6/10/11)、得分钳位(25/35/45)、限价/15%缺漏与人民币大写边界全部通过"
        if passed
        else "; ".join(failures)
    )
    return EvalResult(
        "ORA-03", "oracle", "M4", "基准价、限价、缺漏与人民币大写精确边界", passed, evidence,
        priority="P0", related_req="F7/F9",
    )


def _eval_thresholds_and_diff_guard(golden: dict[str, Any]) -> EvalResult:
    tb = golden["threshold_boundaries"]
    failures: list[str] = []

    for c in tb["ocr_confidence_pct"]:
        needs = True if c["value"] is None else Decimal(c["value"]) < Decimal("85.00")
        if needs is not c["requires_manual_review"]:
            failures.append(f"OCR boundary failed: {c}")

    for c in tb["waiver_reason_length"]:
        if (len(c["text"].strip()) >= 8) is not c["allowed"]:
            failures.append(f"Waiver length failed: {c}")

    for c in tb["rule_config_cert_warn_days"]:
        if (1 <= int(c["days"]) <= 730) is not c["allowed"]:
            failures.append(f"Rule days boundary failed: {c}")

    base = ["第一章 投标函：总报价肆佰陆拾贰万元整。", "第五章 承诺严格响应全部星号条款。"]
    ok_same, a0, d0 = check_zero_char_diff(base, [p.replace("\n", "\r\n") for p in base])
    ok_tamper, a1, d1 = check_zero_char_diff(base, ["第一章 投标函：总报价肆佰陆拾壹万元整。", base[1]])
    ok_swap, a2, d2 = check_zero_char_diff(base, [base[1], base[0]])
    if not (ok_same and a0 == 0 and d0 == 0):
        failures.append("相同正文 Diff 误报")
    if ok_tamper or a1 == 0 or d1 == 0:
        failures.append("1 字篡改未被 Diff 拦截")
    if ok_swap or a2 == 0 or d2 == 0:
        failures.append("段落换序未被 Diff 拦截")

    passed = len(failures) == 0
    evidence = (
        "OCR 84.99%/85%、豁免 7/8 字、预警 0/1/730/731 天与 0 字 Diff(含 1 字篡改/换序)全部通过"
        if passed
        else "; ".join(failures)
    )
    return EvalResult(
        "ORA-04", "oracle", "M6", "阈值边界与 0 字变更 Diff 守卫核验", passed, evidence,
        priority="P0", related_req="F4/F10/F11/F13",
    )


def _eval_grader_mutation_tests(eval_dir: Path, golden: dict[str, Any], adversarial: dict[str, Any]) -> EvalResult:
    base_pass = load_json(eval_dir / "fixtures/sample_blackbox_output_pass.json")
    baseline_errors = verify_blackbox_output(base_pass, golden, adversarial)
    if baseline_errors:
        return EvalResult(
            "ORA-05", "oracle", "M7", "黑盒评判器正向与 10 项变异拦截自检", False, f"正向样本未通过: {baseline_errors}",
            priority="P0", related_req="F7–F14",
        )

    synth_phone = "138" + "0013" + "8000"
    mutations: list[tuple[str, Any]] = [
        ("业绩误重复计分2.50", lambda d: d["performance"].__setitem__("score", "2.50")),
        ("漏报CERT-004红项", lambda d: d["certificates"][3].__setitem__("risk_level", "green")),
        ("漏报*1星号红项", lambda d: d["star_clauses"]["star_1_xinchuang"].__setitem__("risk_level", "yellow")),
        ("漏报PERF-006缺页", lambda d: d["performance"].__setitem__("warning_missing_pages_codes", [])),
        ("排版1字篡改", lambda d: d["layout_diff"].__setitem__("added_chars", 1)),
        ("7字豁免理由", lambda d: d["final_review"].__setitem__("waiver_reason", "七个字的理由啊")),
        ("豁免缺风险自查页", lambda d: d["final_review"].__setitem__("risk_notice_cover_included", False)),
        ("绿项触发大模型调用", lambda d: d["outbound_telemetry"].__setitem__("green_item_llm_calls", 1)),
        ("助手禁用语100%准确", lambda d: d["assistant_messages"].append("AI 保证 100% 准确。AI 建议，请以原文和规则校验为准")),
        ("外发日志泄露手机号", lambda d: d["outbound_telemetry"]["outbound_logs"].append({"segment_ref": synth_phone})),
    ]

    missed: list[str] = []
    for label, mutator in mutations:
        mutated = copy.deepcopy(base_pass)
        mutator(mutated)
        if not verify_blackbox_output(mutated, golden, adversarial):
            missed.append(label)

    passed = len(missed) == 0
    evidence = (
        f"参考输出 0 误差通过；{len(mutations)}/{len(mutations)} 项注入缺陷变异均被评判器成功拦截"
        if passed
        else f"漏拦变异: {', '.join(missed)}"
    )
    return EvalResult(
        "ORA-05", "oracle", "M7", "黑盒评判器正向与 10 项变异拦截自检", passed, evidence,
        priority="P0", related_req="F7–F14",
    )


def _eval_acceptance_report_format() -> EvalResult:
    pass_sample = [
        EvalResult("TC-M0-01", "oracle", "M0", "构建与预览", True, "通过", priority="P0", is_regression=True),
        EvalResult("TC-UX-01", "oracle", "M1", "四态校验", True, "通过", priority="P1"),
    ]
    fail_sample = [
        EvalResult("TC-F7-02", "oracle", "M4", "业绩不重复计分", False, "错算为 2.50", priority="P0", related_req="F7"),
    ]
    md_pass = render_acceptance_report(pass_sample, pr_label="PR #9", milestone_label="M0")
    md_fail = render_acceptance_report(fail_sample, pr_label="PR #9", milestone_label="M4")

    required_markers = (
        "## 1. 验收结果总览",
        "P0（阻断项）",
        "P1（重要项）",
        "P2（建议项）",
        "相邻流程回归",
        "## 2. 逐项验收证据表",
        "## 3. 缺陷清单",
        "## 4. 与 Plan 及原型的偏离核对",
        "## 5. 交棒去向",
    )
    issues: list[str] = []
    if not md_pass.startswith("验收结论：通过"):
        issues.append("通过报告首行不是「验收结论：通过」")
    if "本次验收无未解决缺陷" not in md_pass:
        issues.append("无缺陷报告缺少标准空缺陷说明")
    if not md_fail.startswith("验收结论：不通过") or "| BUG-001 | P0 |" not in md_fail:
        issues.append("失败报告未正确输出「验收结论：不通过」或 BUG-001 标准行")
    for marker in required_markers:
        if marker not in md_pass or marker not in md_fail:
            issues.append(f"报告缺少必需章节/字段: {marker}")

    passed = len(issues) == 0
    evidence = "通过/不通过双态报告均严格对齐 ACCEPTANCE_REPORT_TEMPLATE.md（含 P0/P1/P2 汇总与 BUG-001 缺陷单）" if passed else "; ".join(issues)
    return EvalResult(
        "ORA-06", "oracle", "M0", "标准验收报告生成器模板对齐自检", passed, evidence,
        priority="P0", is_regression=True, related_req="报告模板",
    )


def run_oracle_evals(repo_root: Path, eval_dir: Path) -> list[EvalResult]:
    """Run Suite C deterministic business oracle & mutation self-tests."""
    golden = load_json(eval_dir / "fixtures/f7_golden_expectations.json")
    adversarial = load_json(eval_dir / "fixtures/adversarial_cases.json")
    return [
        _eval_main_sample_oracle(repo_root, golden),
        _eval_smoke_sample_oracle(repo_root, golden),
        _eval_pricing_and_rmb_boundaries(golden),
        _eval_thresholds_and_diff_guard(golden),
        _eval_grader_mutation_tests(eval_dir, golden, adversarial),
        _eval_acceptance_report_format(),
    ]
