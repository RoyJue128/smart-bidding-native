#!/bin/bash
# 仅向本机数据目录对应的服务请求停机。不会按端口或 PID 终止进程。
# 停止不依赖 Web 工具链、模型配置或应用构建。
set -euo pipefail
umask 077
unset DEEPSEEK_API_KEY DEEPSEEK_BASE_URL DEEPSEEK_MODEL
[[ $# == 0 ]] || { echo '停止不接受参数。' >&2; exit 2; }
cd -- "${BASH_SOURCE[0]%/*}/../.."
[[ -x apps/api/.venv/bin/python ]] || { echo '请先恢复本副本的 Python 环境。' >&2; exit 1; }
exec apps/api/.venv/bin/python -E -B -m scripts.dev.persistent_local stop
