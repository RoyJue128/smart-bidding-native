#!/usr/bin/env bash
# 预发部署前置硬门禁（阶段五 · 本地试用同版本放行拦截）
# 退出码 2 = 拦截，0 = 放行。严禁跳过或绕过；不接触任何云端或生产凭据。
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 -B "${script_dir}/staging_gate.py" "$@"
