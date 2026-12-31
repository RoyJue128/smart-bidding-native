#!/usr/bin/env bash
# 运行 tests 下全部 Python 业务测试，验证实际执行数和 M0 到 M7 必需套件。
# 默认回归在依赖准备后离线执行。显式 --m1-local 至 --m7-local 单独启动隔离集成，M0 独占实验仍由 measure.sh 负责。
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lint-app.sh"
m0_environment
# 测试默认离线，模型适配器只在受控的回环用例中显式注入。
unset DEEPSEEK_API_KEY DEEPSEEK_BASE_URL DEEPSEEK_MODEL
m0_require_api
m0_require_web

if [[ $# == 1 && ( $1 == '--m1-local' || $1 == '--m2-local' || $1 == '--m3-local' || $1 == '--m4-local' || $1 == '--m5-local' || $1 == '--m6-local' || $1 == '--m7-local' ) ]]; then
    [[ -f apps/web/node_modules/@playwright/test/cli.js && -s apps/web/dist/assets/login.js \
        && -s apps/web/dist/assets/theme.css ]] || m0_error '需先完成工作台构建和浏览器准备'
    # 失败时也禁止把带临时账号的登录表单快照写入错误上下文。
    export PLAYWRIGHT_NO_COPY_PROMPT=1 NODE_PATH="$PWD/apps/web/node_modules"
    # 复制的 pnpm 启动脚本可能保留来源目录，用同一副本的锁版 CLI 和模块路径。
    if [[ $1 == '--m7-local' ]]; then
        export M7_LOCAL=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
        "$M0_PYTHON" -B -m tests.m7.live
        cd apps/web
        exec node node_modules/@playwright/test/cli.js test 'review.spec.ts' 'offline.spec.ts' 'visual.spec.ts' --grep '@M7' --workers '1'
    fi
    if [[ $1 == '--m6-local' ]]; then
        export M6_LOCAL=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
        "$M0_PYTHON" -B -m tests.m6.live
        cd apps/web
        exec node node_modules/@playwright/test/cli.js test 'layout.spec.ts' --grep '@M6' --workers '1'
    fi
    if [[ $1 == '--m5-local' ]]; then
        export M5_LOCAL=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
        "$M0_PYTHON" -B -m tests.m5.live
        cd apps/web
        exec node node_modules/@playwright/test/cli.js test 'authoring.spec.ts' --grep '@M5' --workers '1'
    fi
    if [[ $1 == '--m4-local' ]]; then
        export M4_LOCAL=1
        "$M0_PYTHON" -B -m tests.m4.live
        cd apps/web
        exec node node_modules/@playwright/test/cli.js test 'matching.spec.ts' --grep '@M4' --workers '1'
    fi
    cd apps/web
    if [[ $1 == '--m3-local' ]]; then
        export M3_LOCAL=1
        exec node node_modules/@playwright/test/cli.js test 'interpret.spec.ts' --grep '@M3' --workers '1'
    fi
    if [[ $1 == '--m2-local' ]]; then
        export M2_LOCAL=1
        exec node node_modules/@playwright/test/cli.js test 'library.spec.ts' --grep '@M2' --workers '1'
    fi
    export M1_LOCAL=1
    exec node node_modules/@playwright/test/cli.js test 'shell.spec.ts' --grep '@M1' --workers '1'
fi
[[ $# == 0 ]] || m0_error '仅支持默认回归、--m1-local、--m2-local、--m3-local、--m4-local、--m5-local、--m6-local 或 --m7-local'

# 仅在一次性托管作业准备默认回归所需的排版镜像，本机仍使用完整离线镜像。
if [[ "${GITHUB_ACTIONS:-}" == true && "${CI:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]; then
    "$M0_PYTHON" -B -m scripts.dev.prepare_ci_layout
fi

"$M0_PYTHON" -B -c '
import sys
from pathlib import Path

import pytest


class BusinessRuns:
    def __init__(self):
        self.executed = set()
        self.omitted = False

    def pytest_runtest_logreport(self, report):
        if report.skipped or hasattr(report, "wasxfail"):
            self.omitted = True
        elif report.when == "call" and report.passed:
            self.executed.add(report.nodeid)

    def pytest_collectreport(self, report):
        if report.skipped:
            self.omitted = True

    def pytest_deselected(self, items):
        if items:
            self.omitted = True


runs = BusinessRuns()
status = pytest.main(["-p", "no:cacheprovider", "-q", "--tb=short", "tests"], plugins=[runs])
if status:
    sys.exit(status)
required = {
    Path("tests") / f"test_{name}.py"
    for name in (
        "poc", "guard", "contracts", "boundaries", "capacity", "anchors", "sampling", "host_client",
        "identity", "rls", "workflow", "jobs", "audit", "workbench_contract",
        "uploads", "library", "history", "rules", "library_rls", "ocr", "retrieval",
        "tender_extractor", "outbound", "tender_rls", "tender_documents", "tenders", "addenda",
        "match_import", "matching_rls", "matching_advice", "risks", "pricing", "decisions",
        "sections_rls", "authoring_skills", "outline", "sections", "tables",
        "trial_terms", "author_changes", "effective_changes",
        "layout", "diff", "render", "layout_rls", "layout_pagination",
        "review", "export", "archive", "offline", "performance", "export_rls",
        "online_service", "online_service_gate", "online_service_models", "online_service_points",
        "online_service_semantics", "deepseek", "deepseek_wire", "deepseek_evidence", "deepseek_semantics",
        "outbound_storage", "persistent_local",
    )
}
required.update(Path("tests/m2") / name for name in ("test_contract.py", "test_materials.py"))
required.update(Path("tests/m3") / name for name in ("test_contract.py", "test_materials.py"))
required.add(Path("tests/m3/test_evidence.py"))
required.update(Path("tests/m4") / name for name in ("test_contract.py", "test_materials.py"))
required.update(Path("tests/m5") / name for name in ("test_contract.py", "test_materials.py"))
required.update(Path("tests/m6") / name for name in ("test_contract.py", "test_samples.py"))
required.update(Path("tests/m7") / name for name in ("test_contract.py", "test_samples.py", "test_report.py"))
required.add(Path("tests/trial/test_configuration.py"))
completed = {Path(test.split("::", 1)[0]) for test in runs.executed}
if runs.omitted or not required.issubset(completed):
    sys.exit("业务测试未完整执行，检查用例收集、筛选和跳过记录")
print(f"业务测试实际通过 {len(runs.executed)} 项，独占实验另行核验")
'

node --test tests/unit/anchor.test.ts
node --test tests/unit/workbench*.ts
node --test tests/unit/library*.test.ts tests/unit/history*.test.ts tests/unit/rules*.test.ts
node --test tests/unit/interpret*.test.ts
node --test tests/unit/matching*.test.ts
node --test tests/unit/writing*.test.ts
node --test tests/unit/layout*.test.ts
node --test tests/unit/review*.test.ts
node --test tests/unit/assistant*.test.ts
