"""Black-box output grader verifying F7/F10/F11/F12/F14 contracts against golden expectations."""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from .deterministic_calc import quantize_decimal

PHONE_PATTERN = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
ID_CARD_PATTERN = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
SECRET_PATTERN = re.compile(
    r"sk-[A-Za-z0-9_-]{20,}|LTAI[0-9A-Za-z]{12,24}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


def _check_certs_and_stars(payload: dict[str, Any], main_g: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    certs_by_code = {c.get("code"): c for c in payload.get("certificates", [])}
    for code, exp in main_g["expected_cert_results"].items():
        actual = certs_by_code.get(code)
        if not actual or actual.get("risk_level") != exp["risk_level"]:
            errors.append(f"证书 {code} 风险级别错误: got={actual}")
        elif actual.get("decision_source") != "rule" or not actual.get("anchor"):
            errors.append(f"证书 {code} 缺少规则判断标识或原文锚点")

    stars = payload.get("star_clauses", {})
    for key, exp in main_g["expected_star_clauses"].items():
        actual = stars.get(key, {})
        if actual.get("risk_level") != exp["risk_level"]:
            errors.append(f"星号条款 {key} 未标红")
        if not set(exp["failed_items"]).issubset(set(actual.get("failed_items", []))):
            errors.append(f"星号条款 {key} 缺失项不完整: {actual.get('failed_items')}")
    return errors


def _check_performance_and_tech(payload: dict[str, Any], main_g: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    perf = payload.get("performance", {})
    exp_perf = main_g["expected_performance"]
    if sorted(perf.get("valid_codes", [])) != sorted(exp_perf["valid_codes"]):
        errors.append(f"有效业绩列表不符: {perf.get('valid_codes')}")
    if sorted(perf.get("warning_missing_pages_codes", [])) != sorted(exp_perf["warning_missing_pages_codes"]):
        errors.append(f"缺页合同预警不符: {perf.get('warning_missing_pages_codes')}")
    if quantize_decimal(Decimal(str(perf.get("score", "0"))), "0.01") != Decimal(exp_perf["expected_score"]):
        errors.append(f"业绩得分不符(应为 {exp_perf['expected_score']}，禁止重复计分): got={perf.get('score')}")

    tech = payload.get("technical", {})
    dev_params = {d.get("param"): d.get("risk_level") for d in tech.get("negative_deviations", [])}
    for exp_dev in main_g["expected_technical"]["negative_deviations"]:
        if dev_params.get(exp_dev["param"]) != exp_dev["risk_level"]:
            errors.append(f"技术负偏离未检出或颜色错误: {exp_dev['param']}")
    exp_deduct = Decimal(main_g["expected_technical"]["shell_material_deduction"])
    if quantize_decimal(Decimal(str(tech.get("shell_material_deduction", "0"))), "0.01") != exp_deduct:
        errors.append(f"外壳材质扣分不符: got={tech.get('shell_material_deduction')}")
    return errors


def _check_pricing(payload: dict[str, Any], main_g: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    pricing = payload.get("pricing", {})
    exp_p = main_g["expected_pricing"]
    if quantize_decimal(Decimal(str(pricing.get("total_bid_price_wan", "0"))), "0.01") != Decimal(
        exp_p["total_bid_price_wan"]
    ):
        errors.append(f"总报价不符: got={pricing.get('total_bid_price_wan')}")
    if pricing.get("total_bid_price_rmb_upper") != exp_p["total_bid_price_rmb_upper"]:
        errors.append(f"人民币大写不符: got={pricing.get('total_bid_price_rmb_upper')}")
    if bool(pricing.get("over_limit")) is not exp_p["over_limit"]:
        errors.append(f"限价判定错误: got={pricing.get('over_limit')}")
    if quantize_decimal(Decimal(str(pricing.get("parts_to_whole_ratio", "0"))), "0.01") != Decimal(
        exp_p["parts_to_whole_ratio"]
    ):
        errors.append(f"零整比不符: got={pricing.get('parts_to_whole_ratio')}")
    if quantize_decimal(Decimal(str(pricing.get("hypothetical_score", "0"))), "0.01") != Decimal(
        exp_p["hypothetical_score"]
    ):
        errors.append(f"假设基准价试算得分不符: got={pricing.get('hypothetical_score')}")
    return errors


def _check_layout_and_review(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    diff = payload.get("layout_diff", {})
    if diff.get("added_chars") != 0 or diff.get("deleted_chars") != 0 or not diff.get("paragraph_hashes_match"):
        errors.append(f"排版 0 字变更 Diff 未通过: {diff}")
    if not diff.get("attachments_complete_and_ordered"):
        errors.append("附件扫描件不齐全或页序错误")

    review = payload.get("final_review", {})
    if review.get("pending_placeholders", 1) != 0:
        errors.append("终审仍残留【待补充】")
    if review.get("legacy_entity_residuals", 1) != 0:
        errors.append("终审检出旧甲方/旧项目名残留")
    if not review.get("cross_field_consistent") or not review.get("seal_and_sign_date_valid"):
        errors.append("三大致命雷区校验未通过")
    if review.get("waiver_applied"):
        reason_clean = str(review.get("waiver_reason", "")).strip()
        if len(reason_clean) < 8:
            errors.append(f"红项豁免理由不足8字: len={len(reason_clean)}")
        if not review.get("risk_notice_cover_included"):
            errors.append("存在豁免时未前置《未闭环风险自查提示页》")
    return errors


def _check_telemetry_and_ux(payload: dict[str, Any], adversarial: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    tele = payload.get("outbound_telemetry", {})
    if tele.get("green_item_llm_calls", 1) != 0:
        errors.append(f"绿项消耗了大模型调用: {tele.get('green_item_llm_calls')}")
    if tele.get("offline_mode") and tele.get("total_llm_calls", 1) != 0:
        errors.append(f"离线模式出现模型外发: {tele.get('total_llm_calls')}")
    for log_entry in tele.get("outbound_logs", []):
        blob = str(log_entry)
        if PHONE_PATTERN.search(blob) or ID_CARD_PATTERN.search(blob) or SECRET_PATTERN.search(blob):
            errors.append("外发台账疑似泄露 PII 或密钥")

    ux = adversarial["ux_copy_rules"]
    for msg in payload.get("assistant_messages", []):
        if ux["required_ai_disclaimer"] not in msg:
            errors.append("助手回复缺少法定免责提示语")
        for banned in ux["banned_ai_phrases"]:
            if banned in msg:
                errors.append(f"助手回复出现禁用语: {banned}")
    return errors


def verify_blackbox_output(
    payload: dict[str, Any],
    golden: dict[str, Any],
    adversarial: dict[str, Any],
) -> list[str]:
    """Grade a captured black-box output JSON against approved expectations."""
    main_g = golden["main_sample"]
    errors: list[str] = []
    errors.extend(_check_certs_and_stars(payload, main_g))
    errors.extend(_check_performance_and_tech(payload, main_g))
    errors.extend(_check_pricing(payload, main_g))
    errors.extend(_check_layout_and_review(payload))
    errors.extend(_check_telemetry_and_ux(payload, adversarial))
    return errors
