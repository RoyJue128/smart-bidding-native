#!/usr/bin/env bash
# 运行 tests 下全部 Python 业务测试，验证实际执行数和每个 M0 套件。
# 不启动服务或独占测量，浏览器和容量实测由 measure.sh 单独负责。
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lint-app.sh"
m0_environment
m0_require_api
m0_require_web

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
required = {f"test_{name}.py" for name in ("poc", "guard", "contracts", "boundaries", "capacity")}
completed = {Path(test.split("::", 1)[0]).name for test in runs.executed}
if runs.omitted or not required.issubset(completed):
    sys.exit("业务测试未完整执行，检查用例收集、筛选和跳过记录")
print(f"业务测试实际通过 {len(runs.executed)} 项，独占实验另行核验")
'

node --test tests/unit/anchor.test.ts
