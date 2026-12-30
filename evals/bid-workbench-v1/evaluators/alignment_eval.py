"""Suite B: Cross-document consistency evals across spec, architecture, plan, and eval fixtures."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import EvalResult, load_json, read_text


def _check_approved_headers(repo_root: Path) -> EvalResult:
    docs = [
        "specs/bid-workbench-v1.spec.md",
        "plans/bid-workbench-v1.architecture.md",
        "plans/bid-workbench-v1.plan.md",
    ]
    failures: list[str] = []
    for rel in docs:
        path = repo_root / rel
        if not path.is_file():
            failures.append(f"缺失 {rel}")
            continue
        header = "\n".join(read_text(path).splitlines()[:10])
        if "状态：已批准" not in header:
            failures.append(f"{rel} 头部未标注「状态：已批准」")

    spec_header = "\n".join(read_text(repo_root / "specs/bid-workbench-v1.spec.md").splitlines()[:10])
    if "intent/bid-workbench-v1.md" not in spec_header:
        failures.append("spec 未声明源自 intent/bid-workbench-v1.md")

    passed = len(failures) == 0
    evidence = "spec / architecture / plan 均为已批准基线且制品链完整" if passed else "; ".join(failures)
    return EvalResult("ALIGN-01", "alignment", "M0", "已批准三文档状态与制品链一致", passed, evidence)


def _check_f1_f15_traceability(repo_root: Path, eval_dir: Path) -> EvalResult:
    spec_text = read_text(repo_root / "specs/bid-workbench-v1.spec.md")
    plan_text = read_text(repo_root / "plans/bid-workbench-v1.plan.md")
    cases_text = read_text(eval_dir / "BLACKBOX_TEST_CASES.md")

    missing: list[str] = []
    for idx in range(1, 16):
        fid = f"F{idx}"
        if not re.search(rf"\|\s*{fid}\s*\|", spec_text):
            missing.append(f"spec:{fid}")
        if not re.search(rf"\|\s*{fid}\s*\|", plan_text):
            missing.append(f"plan:{fid}")
        if f"BB-{fid}-" not in cases_text:
            missing.append(f"blackbox:{fid}")

    passed = len(missing) == 0
    evidence = "F1–F15 在 spec、plan 追溯矩阵与黑盒用例清单中 100% 闭环" if passed else f"缺失追踪: {', '.join(missing)}"
    return EvalResult("ALIGN-02", "alignment", "M0", "F1–F15 跨文档与黑盒用例全量追溯", passed, evidence)


def _check_skills_states_and_guards(repo_root: Path, adversarial: dict[str, Any]) -> EvalResult:
    spec_text = read_text(repo_root / "specs/bid-workbench-v1.spec.md")
    arch_text = read_text(repo_root / "plans/bid-workbench-v1.architecture.md")
    missing: list[str] = []

    for skill in adversarial["required_atomic_skills"]:
        if skill not in spec_text or skill not in arch_text:
            missing.append(f"skill:{skill}")
    for state in adversarial["stage_states"]:
        if state not in spec_text or state not in arch_text:
            missing.append(f"state:{state}")
    for panel in adversarial["forbidden_tools_and_ui"]["ui_panels"]:
        if panel not in spec_text or panel not in arch_text:
            missing.append(f"ui_panel:{panel}")
    for tool in ("plugin_manager", "computer-use"):
        if tool not in spec_text or tool not in arch_text:
            missing.append(f"tool:{tool}")

    passed = len(missing) == 0
    evidence = "7 个原子技能、5 态状态机与受控裁剪清单在 spec/architecture/fixture 中完全一致" if passed else f"不一致: {', '.join(missing)}"
    return EvalResult("ALIGN-03", "alignment", "M0", "原子技能、状态机与裁剪红线对齐", passed, evidence)


def _check_sample_fixture_anchoring(repo_root: Path, golden: dict[str, Any]) -> EvalResult:
    tender_main = read_text(repo_root / "sample_data/tender_sample_02_uav_grid_desensitized.md")
    profile_main = load_json(repo_root / "sample_data/bidder_profile_uav_grid_sample.json")
    smoke_profile = load_json(repo_root / "sample_data/company_qualifications_sample.json")

    failures: list[str] = []
    if golden["main_sample"]["tender_code"] not in tender_main:
        failures.append("主样本编号未命中 tender_sample_02")
    if profile_main["target_tender_code"] != golden["main_sample"]["tender_code"]:
        failures.append("bidder_profile target_tender_code 与黄金预期不一致")
    if str(profile_main["bidder"]["bid_deadline"]) != golden["main_sample"]["bid_deadline"]:
        failures.append("主样本开标日与黄金预期不一致")

    cert_codes = {c["code"] for c in profile_main["qualifications_and_certs"]}
    if set(golden["main_sample"]["expected_cert_results"].keys()) != cert_codes:
        failures.append("主样本证书集合与黄金预期不一致")

    perf_codes = {p["code"] for p in profile_main["contracts_performance"]}
    expected_perf = set(golden["main_sample"]["expected_performance"]["valid_codes"]) | set(
        golden["main_sample"]["expected_performance"]["excluded_codes"]
    )
    if perf_codes != expected_perf:
        failures.append("主样本合同业绩集合与黄金预期不一致")

    smoke_codes = {q["code"] for q in smoke_profile["qualifications"]}
    if set(golden["smoke_sample"]["expected_cert_results"].keys()) != smoke_codes:
        failures.append("轻量样本资质集合与黄金预期不一致")

    passed = len(failures) == 0
    evidence = "主样本与轻量样本实体编号、截止日期与黄金预期 100% 锚定" if passed else "; ".join(failures)
    return EvalResult("ALIGN-04", "alignment", "M4", "脱敏样本与黄金预期基准完全锚定", passed, evidence)


def run_alignment_evals(repo_root: Path, eval_dir: Path) -> list[EvalResult]:
    """Run all Suite B cross-document alignment evals."""
    golden = load_json(eval_dir / "fixtures/f7_golden_expectations.json")
    adversarial = load_json(eval_dir / "fixtures/adversarial_cases.json")
    return [
        _check_approved_headers(repo_root),
        _check_f1_f15_traceability(repo_root, eval_dir),
        _check_skills_states_and_guards(repo_root, adversarial),
        _check_sample_fixture_anchoring(repo_root, golden),
    ]
