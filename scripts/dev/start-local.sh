#!/bin/bash
# 仅进入本副本的锁版 Python 服务入口。模型配置由服务端解析。
# 不在 shell 展开配置，不启动演示或自动登录。
set -euo pipefail
umask 077
[[ $# == 0 ]] || { echo '启动不接受参数，请在服务端配置环境。' >&2; exit 2; }
cd -- "${BASH_SOURCE[0]%/*}/../.."
[[ -x apps/api/.venv/bin/python ]] || { echo '请先按手册准备 Python 3.12 环境。' >&2; exit 1; }
exec apps/api/.venv/bin/python -E -B -m scripts.dev.persistent_local start
