# 智能标书工作台第一版 · 离线评测与黑盒验收指南

- 关联需求：`bid-workbench-v1`
- 依据基线：`specs/bid-workbench-v1.spec.md`、`plans/bid-workbench-v1.architecture.md`、`plans/bid-workbench-v1.plan.md`（均已获批合入 `main`）
- 维护角色：`S4-测试与评测官`（独立黑盒视角，不依赖业务内部实现）
- 脱敏样本：`sample_data/`（只读不可信数据输入）

## 1. 本评测集的定位与双重职责

本目录同时承担阶段四的两项核心职责：

1. **AI 规则与治理回归评测（离线常驻运行）**：检验 `AGENTS.md`、`.agents/skills/security-compliance`、`.agents/skills/ux-brand-standards`、`.agents/verifier/VERIFIER.md`、`scripts/gates/`、`scripts/loop/route.py` 与脱敏样本红线是否持续生效。规则文件变动或每日定时运行均可执行。
2. **M0–M7 黑盒测试与验收基线（测试左移，与 S3 并行）**：在业务代码合入前，依据已批准的规格、架构、计划与脱敏样本，提前冻结黑盒测试用例清单、黄金预期值、对抗用例及自动化判定脚本。S3 各里程碑 PR 打开后，S4 直接使用本评测集独立验证并产出符合 `VERIFIER.md` 格式的验收证据。

## 2. 目录结构

| 文件 | 用途 |
| --- | --- |
| `EVAL_GUIDE.md` | 本指南：运行方式、里程碑映射与扩展规范 |
| `BLACKBOX_TEST_CASES.md` | 完整黑盒测试用例清单（覆盖 M0 PoC、F1–F15、UI/UX 四态三主题、性能与安全对抗） |
| `fixtures/f7_golden_expectations.json` | 脱敏主样本与轻量样本的确定性黄金预期及边界向量 |
| `fixtures/adversarial_cases.json` | 提示词注入、越权跳阶段、跨组织隔离、文案禁词与错误信封契约用例 |
| `fixtures/sample_blackbox_output_pass.json` | 黑盒输出校验契约的参考通过样本（用于离线自测校验器） |
| `evaluators/governance_eval.py` | 套件 A：治理门禁、并行路由、密钥/PII 扫描、规则文档与样本完整性评测 |
| `evaluators/alignment_eval.py` | 套件 B：Spec / Architecture / Plan / 黄金预期跨文档一致性评测 |
| `evaluators/deterministic_calc.py` | 独立 Decimal 确定性计算器（基准价、报价分、人民币大写、证书状态、0 字 Diff） |
| `evaluators/output_grader.py` | 黑盒输出 JSON 契约评判器（F7 陷阱、排版 Diff、三大雷区、豁免、外发与文案规则） |
| `evaluators/business_oracle.py` | 套件 C：主/轻量样本确定性基准核对、边界断言与 10 项变异拦截自检 |
| `evaluators/http_probe.py` | 套件 D：标准库黑盒 HTTP 契约探针（用于 M0–M7 本地服务启动后的黑盒接口核验） |
| `run_evals.py` | 统一离线/验收执行入口，支持按里程碑过滤并输出 JSON / Markdown 证据 |

## 3. 运行方式（仅依赖 Python 标准库）

在仓库根目录或本 worktree 根目录执行：

```bash
# 1. 离线全量评测（无需业务代码、无需 API Key、无需外部依赖）
python3 evals/bid-workbench-v1/run_evals.py --mode offline

# 2. 按里程碑查看或筛选评测（M0..M7 或 all）
python3 evals/bid-workbench-v1/run_evals.py --mode offline --milestone M4

# 3. 验收 S3 导出的黑盒业务结果 JSON（M4–M7 联调/验收使用）
python3 evals/bid-workbench-v1/run_evals.py \
  --mode verify-output \
  --input evals/bid-workbench-v1/fixtures/sample_blackbox_output_pass.json

# 4. 对本地运行中的服务执行黑盒 HTTP 契约探针（M0/M1 起使用）
python3 evals/bid-workbench-v1/run_evals.py \
  --mode live-http \
  --base-url http://127.0.0.1:8000 \
  --milestone M1

# 5. 输出结构化 JSON 报告与 VERIFIER.md 格式 Markdown 表格
python3 evals/bid-workbench-v1/run_evals.py \
  --mode offline \
  --json-report /tmp/eval_report.json \
  --markdown-report /tmp/eval_report.md
```

## 4. 里程碑验收对照顺序

| 里程碑 | 必跑离线套件 | 必核对黑盒清单章节 | 联调/验收附加检查 |
| --- | --- | --- | --- |
| M0 | A + B + C | `BB-M0-*`、`BB-F12-01..03`、`BB-F14-01` | `live-http`（`/health`、未登录拦截）、`measure.sh` 三项证据 |
| M1 | A + B + C | `BB-F1-*`、`BB-F2-01..02`、`BB-F5-*`、`BB-F15-01..02` | `live-http`、双组织越权、断线续接、P0/P1/P5 截图 |
| M2 | A + B + C | `BB-F2-03..05`、`BB-F4-*`、`BB-F13-01..02` | 84.99%/85% OCR 双栏复核、历史防串标清洗、旧索引失效 |
| M3 | A + B + C | `BB-F3-*`、`BB-F6-*`、`BB-F12-04` | 多标包隔离、六张底表、原文高亮水印、补遗 Diff、注入对抗 |
| M4 | A + B + C | `BB-F7-*`、`BB-F13-03` | `verify-output` 核对 F7 全量断言、导入原子回滚、绿项零调用 |
| M5 | A + B + C | `BB-F8-*`、`BB-F9-*` | 100% 评分项去重覆盖、双区隔离、四表同源大写、版本回滚 |
| M6 | A + B + C | `BB-F10-*` | 0 字 Diff 篡改注入必拦截、附件页序、草稿水印导出 |
| M7 | A + B + C | `BB-F11-*`、`BB-UX-*`、`BB-NFR-*`、全量回归 | 五类终检、三大雷区、红项阻断与豁免、双格式导出、离线全流程 |

## 5. 回归评测追加规范

每当预发或生产出现一次缺陷（`fix/<名称>` PR 合并后），必须在本目录补充一条永久回归用例：
1. 在 `BLACKBOX_TEST_CASES.md` 末尾新增 `BB-REG-XXX` 条目，记录故障根因与不可回退断言；
2. 在 `fixtures/` 或 `evaluators/` 中补充可自动复跑的断言，确保回归无法静默再次发生。
