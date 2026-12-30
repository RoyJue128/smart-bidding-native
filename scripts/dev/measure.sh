#!/usr/bin/env bash
# 独占轮的本地测量入口，按主聊天核实的前置结果串行执行。
# 不创建环境、不拉取镜像、不自动放行后续阶段，缺条件退出 2。
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1 COREPACK_ENABLE_NETWORK=0 npm_config_offline=true
export M0_PYTHON="$PWD/apps/api/.venv/bin/python"

unverified() {
    printf '%s\n' "未验证：$1" >&2
    exit 2
}

require_exclusive() {
    [[ "${M0_EXCLUSIVE:-}" == "$1" ]] || unverified "未获本轮 $1 独占环境"
    [[ -x "$M0_PYTHON" ]] || unverified '缺少锁版 Python 环境'
    [[ -z "${PYTHONOPTIMIZE:-}" ]] || unverified '不可关闭 Python 断言'
}

check_runtime() {
    [[ "$(node --version)" == v24.22.3 ]] || unverified 'Node 版本不符'
    [[ "$(pnpm --version)" == 11.28.5 ]] || unverified 'pnpm 版本不符'
    "$M0_PYTHON" -B -c '
import json, sys
from pathlib import Path
web = Path("apps/web")
lock = json.loads((web / "harness.lock").read_text())
package = json.loads((web / "package.json").read_text())
assert lock["commit"] == "29eacede0b60be1d4943f53ab40854d55a207ffd"
assert lock["version"] == "0.4.0-rc.2" and sys.version_info[:2] == (3, 12)
assert package["exports"]["./client"] == "./dist/client.js"
assert all(package["dependencies"][name] == lock["version"] for name in lock["packages"])
assert (web / "pnpm-lock.yaml").is_file()
print(json.dumps({k: lock[k] for k in ("commit","version","node","pnpm","openapi")}))
'
}

run_preview() {
    require_exclusive P1
    [[ "$1" == 1 || "$1" == 2 ]] || unverified '需指定本轮干净环境序号 1 或 2'
    [[ ! -e apps/web/dist && -x scripts/dev/build-app.sh ]] || unverified '需干净的构建目录与构建入口'
    check_runtime
    make build
    "$M0_PYTHON" -B -m pytest -p no:cacheprovider -q tests/test_contracts.py tests/test_poc.py
    pnpm --dir 'apps/web' run 'm0:preview'
    printf 'P1 构建轮次 %s/2 实测结束，需汇合两轮证据。\n' "$1"
}

run_guard() {
    require_exclusive P2
    [[ "${M0_PREVIOUS:-}" == P1 ]] || unverified '需先核实 P1 两次独立干净构建与预览'
    check_runtime
    "$M0_PYTHON" -B -m pytest -p no:cacheprovider -q tests/test_guard.py
    "$M0_PYTHON" -B tests/test_guard.py
}

case "${1:-}" in
    P1) run_preview "${2:-}" ;;
    P2) run_guard ;;
    P3)
        require_exclusive P3
        [[ "${M0_PREVIOUS:-}" == P2 ]] || unverified '需先核实 P2'
        shift
        exec "$M0_PYTHON" -B -m tests.test_capacity "$@"
        ;;
    _sample)
        require_exclusive P3
        [[ "${M0_PREVIOUS:-}" == P2 ]] || unverified '需先核实 P2'
        shift
        exec "$M0_PYTHON" -B -m scripts.dev.m0.sampling "$@"
        ;;
    *) unverified 'P1 需两次独立干净构建，P2 需实际守卫与本地接收，P3 需两组 1/2 人采样' ;;
esac
