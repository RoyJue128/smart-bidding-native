#!/usr/bin/env bash
# 本机独立试用验收。只使用临时回环服务、合成账号和专用新卷。
# 临时栈退出即清除，持久实例停机保留。任何步骤失败不得判为通过。
set -euo pipefail
umask 077
unset DEEPSEEK_API_KEY DEEPSEEK_BASE_URL DEEPSEEK_MODEL BID_LOCAL_DIR BID_LOCAL_PORT
source "$(dirname "${BASH_SOURCE[0]}")/lint-app.sh"
[[ $# == 0 ]] || m0_error '试用验收不接受参数'
m0_environment
[[ ! -e .env && ! -L .env ]] || m0_error '请使用没有 .env 的独立验收副本'
if [[ -d apps/web/build/runtime/bin ]]; then
    export PATH="$PWD/apps/web/build/runtime/bin:$PATH"
fi
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 UV_OFFLINE=1 UV_NO_PYTHON_DOWNLOADS=1
export PYTHONPATH="$PWD" PLAYWRIGHT_NO_COPY_PROMPT=1 NODE_PATH="$PWD/apps/web/node_modules"
m0_require_api
m0_require_web
for target in apps/web/dist/assets/login.js apps/web/dist/assets/client.js \
    apps/web/dist/assets/theme.css apps/api/build/api.zip; do
    [[ -s "$target" && ! -L "$target" ]] || m0_error '请先执行 make build'
done
exec "$M0_PYTHON" -B -m tests.trial.live
