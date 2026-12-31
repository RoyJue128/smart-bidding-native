#!/bin/bash
# 只检查预装的本地锁版工具、离线依赖与同源产物。
# 由已清除模型配置的服务进程调用，不下载工具，不改变用户全局 PATH。
set -euo pipefail
unset DEEPSEEK_API_KEY DEEPSEEK_BASE_URL DEEPSEEK_MODEL
source scripts/dev/lint-app.sh
m0_environment
m0_require_api
m0_require_web
for target in apps/web/dist/index.html apps/web/dist/assets/login.js apps/api/build/api.zip; do
    [[ -s "$target" && ! -L "$target" ]] || m0_error '请先在本副本运行 make build'
done
