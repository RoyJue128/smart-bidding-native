#!/usr/bin/env bash
# 用构建后的本机工作台临时演练。默认打开沙箱窗口，--check 验证登录和独立组织六阶段后退出。
# 只使用本机缓存和临时服务，没有外部数据库、密钥、下载或重置入口。
set -euo pipefail
umask 077
source "$(dirname "${BASH_SOURCE[0]}")/lint-app.sh"
m0_environment
if [[ -d apps/web/build/runtime/bin ]]; then
    export PATH="$PWD/apps/web/build/runtime/bin:$PATH"
fi
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 UV_OFFLINE=1 UV_NO_PYTHON_DOWNLOADS=1
export PYTHONPATH="$PWD" PLAYWRIGHT_NO_COPY_PROMPT=1
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != '--check' ) ]]; then
    printf '%s\n' '仅支持 scripts/dev/demo.sh 或 scripts/dev/demo.sh --check' >&2
    exit 2
fi
m0_require_api
m0_require_web
for target in apps/web/dist/index.html apps/web/dist/assets/login.js apps/api/build/api.zip; do
    [[ -s "$target" && ! -L "$target" ]] || m0_error '请先在本副本运行 make build'
done
exec "$M0_PYTHON" -B -m scripts.dev.demo "$@"
