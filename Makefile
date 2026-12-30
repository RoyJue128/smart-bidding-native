.PHONY: help setup test test-governance test-app lint build next deploy-staging deploy-prod rollback

help:
	@echo "make setup          首次克隆后必跑：启用本地门禁"
	@echo "make test           全部测试（必须以 ALL CHECKS PASSED 结束）"
	@echo "make lint           静态检查"
	@echo "make build          构建业务代码"
	@echo "make next           查看每个需求走到哪一步、下一棒是谁"
	@echo "make deploy-staging 部署预发环境（需本地试用同版本通过门禁）"
	@echo "make deploy-prod    部署生产（需要项目负责人授权）"
	@echo "make rollback       回滚到上一个版本"

setup:
	git config core.hooksPath .githooks
	chmod +x .githooks/* scripts/gates/*.sh
	@echo "✅ 本地门禁已启用（.githooks）"

test: test-governance test-app
	@echo "ALL CHECKS PASSED"

test-governance:
	python3 -m unittest discover -s scripts/tests -v

# 业务测试由 S3 在 plan 获批后接入 scripts/dev/test-app.sh。
# apps/ 里已经有代码却没有接入测试时直接失败，不允许"空跑绿灯"。
test-app:
	@if [ -x scripts/dev/test-app.sh ]; then scripts/dev/test-app.sh; \
	elif [ -n "$$(find apps db tests -type f ! -name README.md 2>/dev/null)" ]; then \
	  echo "❌ apps/ db/ tests/ 已有代码，但 scripts/dev/test-app.sh 还没接入"; exit 1; \
	else echo "（业务代码尚未开始，跳过业务测试）"; fi

lint:
	python3 -m py_compile scripts/gates/*.py scripts/loop/*.py scripts/tests/*.py
	bash -n scripts/gates/*.sh .githooks/pre-commit .githooks/pre-push
	@if [ -x scripts/dev/lint-app.sh ]; then scripts/dev/lint-app.sh; fi
	@echo "LINT OK"

build:
	@if [ -x scripts/dev/build-app.sh ]; then scripts/dev/build-app.sh; \
	else echo "（业务代码尚未开始，暂无可构建内容）"; fi

next:
	@python3 scripts/loop/route.py --status

deploy-staging:
	bash scripts/gates/staging-gate.sh
	@test -x scripts/deploy/deploy-staging.sh || { echo "❌ 预发部署脚本尚未实现（阶段五由 S5 按 spec 实现）"; exit 1; }
	scripts/deploy/deploy-staging.sh

deploy-prod:
	bash scripts/gates/production-gate.sh
	@test -x scripts/deploy/deploy-prod.sh || { echo "❌ 生产部署脚本尚未实现（阶段五由 S5 按 spec 实现）"; exit 1; }
	scripts/deploy/deploy-prod.sh

rollback:
	@test -x scripts/deploy/rollback.sh || { echo "❌ 回滚脚本尚未实现（阶段五由 S5 实现并在预发演练）"; exit 1; }
	scripts/deploy/rollback.sh
