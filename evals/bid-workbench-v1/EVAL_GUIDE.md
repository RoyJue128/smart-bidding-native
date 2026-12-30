# Eval Guide: 智能标书工作台第一版（源自 specs/bid-workbench-v1.spec.md，main@1a40aa4）
作者：S4-测试与评测官｜审批：项目负责人｜状态：待审批｜日期：2026-12-30

<!-- 标准：离线评测集须零外部付费依赖即可复跑，同时覆盖「核心业务确定性断言」与「AI/仓库规则合规评测」。 -->

## 1. 评测集定位与双重职责

1. **业务确定性黑盒评测**：不看 S3 内部代码，仅用已批准的 `specs/bid-workbench-v1.spec.md`、`plans/bid-workbench-v1.architecture.md`、`plans/bid-workbench-v1.plan.md` 与 `sample_data/` 脱敏黄金样本，检验核心规则计算（证书到期、星号废标、业绩不重复计分、技术负偏离、Decimal 报价与零整比、基准价截尾与钳位、人民币大写、0 字 Diff、三大致命雷区、豁免与 OCR 边界）、权限隔离、HTTP 契约与导出完整性。
2. **AI 规则与治理回归评测**：当 `AGENTS.md`、`.agents/skills/`、`.agents/verifier/VERIFIER.md`、`scripts/gates/` 或 `scripts/loop/route.py` 变更时，自动验证并行路由、分支目录隔离、修 Bug 锁测试、密钥/PII 拦截与脱敏样本红线仍被稳定遵守。

---

## 2. 目录结构

```text
evals/bid-workbench-v1/
├── BLACKBOX_TEST_CASES.md                 # 黑盒测试用例清单（按 TEST_CASES_TEMPLATE.md，62 条用例）
├── EVAL_GUIDE.md                          # 本运行指南（按 EVAL_GUIDE_TEMPLATE.md）
├── run_evals.py                           # 统一评测入口（仅依赖 Python 3 标准库，支持导出标准验收报告）
├── evaluators/                            # 按职责拆分的评测器模块（单文件 ≤300 行）
│   ├── __init__.py                        # 共享 EvalResult（含优先级 P0/P1/P2 与回归标记）与文件读取
│   ├── governance_eval.py                 # 套件 A：治理门禁、并行路由、密钥/PII 扫描与脱敏样本评测
│   ├── alignment_eval.py                  # 套件 B：Spec / Architecture / Plan / 用例清单 / 夹具一致性评测
│   ├── deterministic_calc.py              # 独立 Decimal 计算器（基准价、报价分、人民币大写、证书与 0 字 Diff）
│   ├── output_grader.py                   # 黑盒输出 JSON 契约评判器（F7/F10/F11/F12/F14 断言）
│   ├── business_oracle.py                 # 套件 C：主/轻量样本确定性基准、边界向量与 10 项变异拦截自检
│   ├── http_probe.py                      # 套件 D：标准库黑盒 HTTP 契约探针（/health、401 登录墙、中文错误信封）
│   └── report_renderer.py                 # 严格对齐 ACCEPTANCE_REPORT_TEMPLATE.md 的 Markdown 报告生成器
└── fixtures/                              # 脱敏黄金期望样本与对抗样本（严禁含真实 PII 与密钥）
    ├── f7_golden_expectations.json        # 主样本/轻量样本黄金预期、基准价/限价/大写/OCR/豁免/预警边界
    ├── adversarial_cases.json             # 提示词注入、禁用工具/面板、状态机、文案禁词与错误信封契约
    └── sample_blackbox_output_pass.json   # 黑盒输出校验契约的参考通过样本（用于离线评判器自测）
```

---

## 3. 一键运行方式

```bash
# 1. 离线全量评测（无需启动业务服务、无需外部 API Key）
python3 evals/bid-workbench-v1/run_evals.py --milestone all

# 2. 按单个里程碑筛选运行（M0 / M1 / M2 / M3 / M4 / M5 / M6 / M7）
python3 evals/bid-workbench-v1/run_evals.py --milestone M0

# 3. 针对本地运行中服务的黑盒契约探针（服务启动后使用，自动叠加 HTTP 契约校验）
python3 evals/bid-workbench-v1/run_evals.py --milestone M1 --base-url http://127.0.0.1:8000

# 4. 导出符合 ACCEPTANCE_REPORT_TEMPLATE.md 格式的验收报告（含 P0/P1/P2 汇总与标准 Bug 清单）
python3 evals/bid-workbench-v1/run_evals.py --milestone all --report-md /tmp/eval-report.md

# 5. 校验 S3 导出的黑盒业务结果 JSON（M4–M7 联调与验收使用）
python3 evals/bid-workbench-v1/run_evals.py \
  --mode verify-output \
  --input evals/bid-workbench-v1/fixtures/sample_blackbox_output_pass.json \
  --report-md /tmp/verify-report.md
```

---

## 4. 里程碑验收对照表

| 里程碑 | 触发时机 | 必跑评测命令 | 放行标准（Pass 线） |
| --- | --- | --- | --- |
| M0 | M0 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone M0 --base-url http://127.0.0.1:8000` | M0 全部 6 条 P0 断言与 PoC P1/P2/P3 通过，`make lint`/`make test`/`make build` 全绿，退出码 0 |
| M1 | M1 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone M1 --base-url http://127.0.0.1:8000` | M1 全部 9 条 P0 断言（含登录墙、双组织隔离、四入口状态机与任务续接）通过，相邻回归 0 失败 |
| M2 | M2 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone M2 --base-url http://127.0.0.1:8000` | M2 全部 5 条 P0 断言（含 84.99%/85% OCR 边界、证书/缺页与历史防串标清洗）通过，相邻回归 0 失败 |
| M3 | M3 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone M3 --base-url http://127.0.0.1:8000` | M3 全部 7 条 P0 断言（含单包隔离、6 张底表、补遗 Diff、批量防误杀与注入对抗）通过，相邻回归 0 失败 |
| M4 | M4 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone M4 --base-url http://127.0.0.1:8000`（并跑 `--mode verify-output`） | M4 全部 7 条 P0 断言与 F7 主/轻量样本陷阱 100% 命中，绿项调用 = 0，相邻回归 0 失败 |
| M5 | M5 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone M5 --base-url http://127.0.0.1:8000` | M5 全部 5 条 P0 断言（100% 去重覆盖、双区隔离、四表同源大写与版本回滚）通过，相邻回归 0 失败 |
| M6 | M6 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone M6 --base-url http://127.0.0.1:8000` | M6 全部 2 条 P0 断言（拼装附件页序、0 字 Diff 守卫与 4 类篡改必拦）通过，相邻回归 0 失败 |
| M7 | M7 `feat/bid-workbench-v1` PR 打开 | `python3 evals/bid-workbench-v1/run_evals.py --milestone all --base-url http://127.0.0.1:8000 --report-md /tmp/m7-report.md` | M0–M7 全量 46 条 P0 100% 通过、离线全流程与性能 SLA 达标、无未解决 P0/P1 缺陷，产出完整验收报告供负责人本地试用确认 |

---

## 5. 永久回归评测追加规范

- **铁律**：每修复 1 个 Bug（`fix/` 合并）或发生 1 次线上异常（阶段六收环），S4 必须在 `eval/bid-workbench-v1` 分支向 `BLACKBOX_TEST_CASES.md`、`fixtures/` 和 `evaluators/` **追加至少 1 条永久回归用例**（编号 `TC-REG-XXX`），并标明来源 PR 或事故编号。
- 禁止为了通过而弱化、删除或跳过既有黄金断言与变异拦截测试。
- 严禁在任何评测脚本、夹具或报告中写入密钥、真实姓名、真实手机号或非 `@example.com` 邮箱。
