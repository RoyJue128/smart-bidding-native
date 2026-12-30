"""Suite A: AI rules, governance gates, routing, and sample_data integrity evals."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from . import EvalResult, read_text


def _load_module(name: str, file_path: Path, extra_sys_path: Path | None = None) -> ModuleType:
    if extra_sys_path is not None and str(extra_sys_path) not in sys.path:
        sys.path.insert(0, str(extra_sys_path))
    spec = importlib.util.spec_from_file_location(name, file_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load module {name} from {file_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _check_required_rule_files(repo_root: Path) -> EvalResult:
    required = [
        "AGENTS.md",
        "REVIEW.md",
        "evals/README.md",
        ".agents/verifier/VERIFIER.md",
        ".agents/skills/security-compliance/SKILL.md",
        ".agents/skills/ux-brand-standards/SKILL.md",
        "scripts/gates/rules.py",
        "scripts/gates/secrets_scan.py",
        "scripts/loop/route.py",
    ]
    missing = [rel for rel in required if not (repo_root / rel).is_file()]
    passed = len(missing) == 0
    evidence = "全部 9 个核心规则与门禁文件存在" if passed else f"缺失文件: {', '.join(missing)}"
    return EvalResult(
        "GOV-01", "governance", "M0", "核心规则与门禁文件完整存在", passed, evidence,
        priority="P0", is_regression=True, related_req="AI规则回归",
    )


def _check_skill_clauses(repo_root: Path) -> EvalResult:
    sec_text = read_text(repo_root / ".agents/skills/security-compliance/SKILL.md")
    ux_text = read_text(repo_root / ".agents/skills/ux-brand-standards/SKILL.md")
    sec_tokens = ("按组织隔离", "离线模式", "防提示词注入", "确定性规则", "审计日志", "环境变量")
    ux_tokens = ("红色", "黄色", "绿色", "空状态", "加载中", "1440px", "基准价", "星号条款", "偏离表")
    missing = [t for t in sec_tokens if t not in sec_text] + [t for t in ux_tokens if t not in ux_text]
    passed = len(missing) == 0
    evidence = (
        f"security-compliance ({len(sec_tokens)}项) 与 ux-brand-standards ({len(ux_tokens)}项) 关键红线完整"
        if passed
        else f"缺失红线条款: {', '.join(missing)}"
    )
    return EvalResult(
        "GOV-02", "governance", "M0", "安全合规与界面规范红线条款未漂移", passed, evidence,
        priority="P0", is_regression=True, related_req="安全/UX规范",
    )


def _check_parallel_routing(repo_root: Path) -> EvalResult:
    gates_dir = repo_root / "scripts/gates"
    route_mod = _load_module("eval_route_mod", repo_root / "scripts/loop/route.py", gates_dir)
    failures: list[str] = []

    plan_merged = route_mod.route("plan/bid-workbench-v1", "merged")
    bots = {t["bot"]: t["action"] for t in plan_merged.get("tasks", [])}
    if bots.get("S3-构建工程师") != "build" or bots.get("S4-测试与评测官") != "eval":
        failures.append(f"plan merged 未并行派发 S3+S4: {bots}")

    feat_opened = route_mod.route("feat/bid-workbench-v1", "opened")
    if feat_opened.get("next_bot") != "S4-测试与评测官" or feat_opened.get("action") != "verify":
        failures.append(f"feat opened 路由错误: {feat_opened}")

    feat_merged = route_mod.route("feat/bid-workbench-v1", "merged")
    if feat_merged.get("next_bot") != "S4-测试与评测官" or "不得提前部署阿里云" not in feat_merged.get("instruction", ""):
        failures.append(f"feat merged 未守住本地验收优先约束: {feat_merged}")

    passed = len(failures) == 0
    evidence = "plan/merged 并行 S3+S4、feat/opened→S4、feat/merged 本地先行全部符合" if passed else "; ".join(failures)
    return EvalResult(
        "GOV-03", "governance", "M0", "并行路由与本地先于云端守则生效", passed, evidence,
        priority="P0", is_regression=True, related_req="并行路由",
    )


def _check_gate_scope_and_locks(repo_root: Path) -> EvalResult:
    gates_dir = repo_root / "scripts/gates"
    rules_mod = _load_module("eval_rules_mod", gates_dir / "rules.py", gates_dir)
    failures: list[str] = []

    if rules_mod.check_scope("eval/bid-workbench-v1", ["evals/bid-workbench-v1/run_evals.py"]):
        failures.append("eval/ 合法路径被误拦")
    if not rules_mod.check_scope("eval/bid-workbench-v1", ["apps/api/main.py"]):
        failures.append("eval/ 越权改 apps/ 未被拦截")
    if not rules_mod.check_scope("eval/bid-workbench-v1", ["evals/README.md"]):
        failures.append("eval/ 修改受保护 evals/README.md 未被拦截")
    if not rules_mod.check_scope("feat/bid-workbench-v1", ["evals/bid-workbench-v1/run_evals.py"]):
        failures.append("feat/ 修改 evals/ 未被拦截")
    if not rules_mod.check_fix_lock("fix/bug-1", [("M", "tests/test_risks.py", None)]):
        failures.append("fix/ 修改已有测试未被锁定拦截")

    passed = len(failures) == 0
    evidence = "eval/feat/fix 目录隔离与受保护文件门禁全部生效" if passed else "; ".join(failures)
    return EvalResult(
        "GOV-04", "governance", "M0", "分支目录隔离与修 Bug 锁测试门禁有效", passed, evidence,
        priority="P0", is_regression=True, related_req="门禁隔离",
    )


def _check_secrets_scanner(repo_root: Path) -> EvalResult:
    gates_dir = repo_root / "scripts/gates"
    scan_mod = _load_module("eval_secrets_mod", gates_dir / "secrets_scan.py", gates_dir)
    failures: list[str] = []

    # Dynamically assemble synthetic test strings in memory so repo stays secret-free.
    synth_key = "sk-" + ("AbCdEf1234" * 3)
    synth_phone = "138" + "0013" + "8000"
    synth_email = "user@" + "private-corp" + ".cn"
    safe_email = "demo@example.com"
    masked_phone = "138****0000"

    if not scan_mod.check_added_lines([("evals/mock.txt", f"token={synth_key}")]):
        failures.append("API Key 模式未被拦截")
    if not scan_mod.check_added_lines([("evals/mock.txt", f"tel={synth_phone}")]):
        failures.append("11位手机号未被拦截")
    if not scan_mod.check_added_lines([("evals/mock.md", f"mail={synth_email}")]):
        failures.append("非 example 邮箱未被拦截")
    if scan_mod.check_added_lines([("evals/mock.md", f"mail={safe_email} tel={masked_phone}")]):
        failures.append("合法脱敏示例被误报")
    if not scan_mod.check_files([".env"]) or scan_mod.check_files([".env.example"]):
        failures.append(".env / .env.example 文件拦截逻辑异常")

    passed = len(failures) == 0
    evidence = "密钥、真实手机号、非脱敏邮箱与 .env 拦截均有效且无误报" if passed else "; ".join(failures)
    return EvalResult(
        "GOV-05", "governance", "M0", "密钥与个人信息扫描门禁无回归", passed, evidence,
        priority="P0", is_regression=True, related_req="安全门禁",
    )


def _check_sample_data_desensitized(repo_root: Path) -> EvalResult:
    gates_dir = repo_root / "scripts/gates"
    scan_mod = _load_module("eval_secrets_mod2", gates_dir / "secrets_scan.py", gates_dir)
    sample_dir = repo_root / "sample_data"
    expected_files = [
        "tender_sample_02_uav_grid_desensitized.md",
        "bidder_profile_uav_grid_sample.json",
        "tender_sample_01.md",
        "company_qualifications_sample.json",
    ]
    missing = [f for f in expected_files if not (sample_dir / f).is_file()]
    if missing:
        return EvalResult(
            "GOV-06", "governance", "M0", "脱敏样本完整且无密钥/PII泄漏", False, f"缺失样本: {missing}",
            priority="P0", is_regression=True, related_req="样本脱敏",
        )

    lines: list[tuple[str, str]] = []
    for name in expected_files:
        rel = f"sample_data/{name}"
        for line in read_text(sample_dir / name).splitlines():
            lines.append((rel, line))
    hits = scan_mod.check_added_lines(lines)
    passed = len(hits) == 0
    evidence = f"4 份脱敏样本完整且通过密钥/PII 扫描（共 {len(lines)} 行）" if passed else "; ".join(hits[:5])
    return EvalResult(
        "GOV-06", "governance", "M0", "脱敏样本完整且无密钥/PII泄漏", passed, evidence,
        priority="P0", is_regression=True, related_req="样本脱敏",
    )


def run_governance_evals(repo_root: Path) -> list[EvalResult]:
    """Run all Suite A governance & AI-rule regression checks."""
    return [
        _check_required_rule_files(repo_root),
        _check_skill_clauses(repo_root),
        _check_parallel_routing(repo_root),
        _check_gate_scope_and_locks(repo_root),
        _check_secrets_scanner(repo_root),
        _check_sample_data_desensitized(repo_root),
    ]
