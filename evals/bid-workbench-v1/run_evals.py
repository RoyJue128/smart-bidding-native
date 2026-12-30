#!/usr/bin/env python3
"""Offline & black-box acceptance evaluation runner for bid-workbench-v1.

Zero third-party dependencies (Python 3 standard library only).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent.parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from evaluators import EvalResult, load_json  # noqa: E402
from evaluators.alignment_eval import run_alignment_evals  # noqa: E402
from evaluators.business_oracle import run_oracle_evals  # noqa: E402
from evaluators.governance_eval import run_governance_evals  # noqa: E402
from evaluators.http_probe import run_live_http_probes  # noqa: E402
from evaluators.output_grader import verify_blackbox_output  # noqa: E402
from evaluators.report_renderer import render_acceptance_report  # noqa: E402

MILESTONE_ORDER = ("M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7")


def _filter_by_milestone(results: list[EvalResult], milestone: str) -> list[EvalResult]:
    if milestone == "all":
        return results
    cutoff = MILESTONE_ORDER.index(milestone)
    allowed = set(MILESTONE_ORDER[: cutoff + 1])
    return [r for r in results if r.milestone in allowed]


def _run_verify_output(input_path: Path) -> list[EvalResult]:
    golden = load_json(EVAL_DIR / "fixtures/f7_golden_expectations.json")
    adversarial = load_json(EVAL_DIR / "fixtures/adversarial_cases.json")
    payload = load_json(input_path)
    errors = verify_blackbox_output(payload, golden, adversarial)
    passed = len(errors) == 0
    evidence = (
        f"输入文件 {input_path.name} 通过全部黑盒确定性/合规/文案断言"
        if passed
        else "; ".join(errors)
    )
    return [
        EvalResult(
            "VERIFY-01",
            "verify_output",
            "M7",
            "黑盒输出产物全量断言核验",
            passed,
            evidence,
            priority="P0",
            related_req="F7/F10/F11/F12/F14",
            how_verified=f"python3 evals/bid-workbench-v1/run_evals.py --mode verify-output --input {input_path.name}",
            expected="F7 陷阱、0 字 Diff、三大雷区、豁免、离线与文案规则全部通过",
        )
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="bid-workbench-v1 离线评测与黑盒验收运行器")
    parser.add_argument(
        "--mode",
        choices=("offline", "verify-output", "live-http"),
        default="offline",
        help="offline=离线评测（传 --base-url 时自动叠加 HTTP 探针）；verify-output=校验导出 JSON；live-http=仅跑 HTTP 探针",
    )
    parser.add_argument(
        "--milestone",
        choices=("all",) + MILESTONE_ORDER,
        default="all",
        help="按目标里程碑累计筛选评测项（默认 all）",
    )
    parser.add_argument("--input", type=Path, help="--mode verify-output 时待校验的黑盒结果 JSON 路径")
    parser.add_argument("--base-url", default=None, help="本地运行中服务地址（传入即启用黑盒 HTTP 契约探针）")
    parser.add_argument("--pr", default="离线评测自检（eval/bid-workbench-v1）", help="验收报告标题中的 PR 标识")
    parser.add_argument("--gate-output-file", type=Path, help="可选：读取 make lint/test 原始末尾输出写入验收报告")
    parser.add_argument("--json-report", type=Path, help="可选：输出结构化 JSON 评测报告")
    parser.add_argument(
        "--report-md",
        "--markdown-report",
        dest="report_md",
        type=Path,
        help="可选：导出严格对齐 ACCEPTANCE_REPORT_TEMPLATE.md 的验收与缺陷报告",
    )
    args = parser.parse_args()

    results: list[EvalResult] = []
    if args.mode == "offline":
        results.extend(run_governance_evals(REPO_ROOT))
        results.extend(run_alignment_evals(REPO_ROOT, EVAL_DIR))
        results.extend(run_oracle_evals(REPO_ROOT, EVAL_DIR))
        if args.base_url:
            results.extend(run_live_http_probes(args.base_url, EVAL_DIR))
    elif args.mode == "verify-output":
        if not args.input:
            parser.error("--mode verify-output 需要指定 --input <path>")
        results.extend(_run_verify_output(args.input))
    elif args.mode == "live-http":
        results.extend(run_live_http_probes(args.base_url or "http://127.0.0.1:8000", EVAL_DIR))

    results = _filter_by_milestone(results, args.milestone)
    passed_count = sum(1 for r in results if r.passed)
    total_count = len(results)

    for r in results:
        mark = "PASS" if r.passed else "FAIL"
        print(f"[{mark}] {r.case_id} ({r.suite}/{r.milestone}/{r.priority}) {r.title} :: {r.evidence}")

    summary = {
        "mode": args.mode,
        "milestone": args.milestone,
        "passed": passed_count,
        "total": total_count,
        "pass_rate": f"{(passed_count / total_count * 100):.1f}%" if total_count else "0.0%",
        "results": [r.to_dict() for r in results],
    }
    print(f"\nEVAL SUMMARY: {passed_count}/{total_count} passed ({summary['pass_rate']})")

    if args.json_report:
        args.json_report.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.report_md:
        gate_text = args.gate_output_file.read_text(encoding="utf-8") if args.gate_output_file else ""
        md_content = render_acceptance_report(
            results,
            pr_label=args.pr,
            milestone_label=args.milestone,
            gate_output=gate_text,
        )
        args.report_md.write_text(md_content, encoding="utf-8")

    return 0 if total_count > 0 and passed_count == total_count else 1


if __name__ == "__main__":
    sys.exit(main())
