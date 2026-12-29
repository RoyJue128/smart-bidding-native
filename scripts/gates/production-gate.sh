#!/usr/bin/env bash
# 生产发布关卡（手册阶段五 · hooks 作为审批关卡）
# 只有满足三条才放行：在 main 上、工作区干净、项目负责人对"这一次要发布的提交"给了授权。
# 退出码 2 = 拦截，提示信息会回到执行它的 Agent。
set -euo pipefail

branch="$(git rev-parse --abbrev-ref HEAD)"
sha="$(git rev-parse HEAD)"
expected="owner-approved:${sha}"

if [ "$branch" != "main" ]; then
  echo "❌ 生产发布只能从 main 发起（当前分支：${branch}）" >&2
  exit 2
fi

if [ -n "$(git status --porcelain)" ]; then
  echo "❌ 工作区有未提交的改动，拒绝发布" >&2
  exit 2
fi

if [ "${RELEASE_APPROVAL:-}" != "$expected" ]; then
  echo "❌ 生产发布需要项目负责人授权，Agent 不得自行授权。" >&2
  echo "   项目负责人确认后执行：RELEASE_APPROVAL=${expected} make deploy-prod" >&2
  exit 2
fi

echo "✅ 发布授权有效：main@${sha}"
