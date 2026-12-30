# Plan: 智能标书工作台第一版（源自 specs/bid-workbench-v1.spec.md，main@ee06657；配套架构：plans/bid-workbench-v1.architecture.md）
作者：S3-构建工程师（只读规划模式产出）｜审批：项目负责人｜状态：待审批｜日期：2026-12-30

<!-- 标准：一个没看过这段对话的工程师，光凭这份计划和 architecture.md 就能按顺序完成实现、排期核对与验收。 -->

## 里程碑与排期总表

**开工到本地可试用，按现有 3 岗预计净历时 58.8–124.2 小时。** 若另设前端、后端各 1 岗，按 5 岗并行初估 47.9–102.4 小时。起点是两份文档获批合入后 M0 开工，终点是完整版本在负责人本机启动、复测通过并交付试用清单。以下为无实测的任务估算，十进制小时仅为便于核算。

| 人员情景 | 累计 Agent 主动工时 | 含机器等待的净历时 | 若完整预留 M0 验证窗口，到本地可试用 |
| --- | --- | --- | --- |
| 现有 S3、S4、S5 | 49.9–99.8 小时 | 58.8–124.2 小时 | 75.7–157 小时 |
| 假设增设前后端各 1 岗 | 54.1–108.2 小时 | 47.9–102.4 小时 | 64.8–135.2 小时 |

[规格 §7.3](../specs/bid-workbench-v1.spec.md#73-阶段三-plan-首步-poc-门禁与部署路径)给 M0 **1–2 天验证窗口**。净历时计入实际任务和本地机器等待的估算。保守排程按连续自然时间预留 24–48 小时，替换 M0 的 7.1–15.2 小时，再加 M1–M7。窗口不重复累加，也不计作 Agent 工时。未验证项不能因窗口结束自动通过。

**另计的时间。** 人工审批和各批等待合并按实际间隔顺延。外部依赖中断、目标机规格待核实、额外资源申请和超出预留轮次的返工单列。负责人集中试用和反馈后的修订发生在交付后，阿里云预发、恢复演练和生产授权另排，均不混入本地交付时长。

**完整版本在本地通过团队检查后，项目负责人集中试用一次。** 中间各批只做团队验证与正常 PR 审批。先做登录、资料库和文件处理，再把招标要求接入匹配、报价与正文，最后验证整本导出。首轮试用从上传单份招标文件开始。

总表和各批标题的工期按 **3 岗 / 5 岗** 列净历时，单位均为小时。

| 里程碑 | 核心交付目标 | 覆盖需求（F 编号） | 前置依赖 | 预估工期 | 验收与退出标准 | 可独立合并 |
| --- | --- | --- | --- | --- | --- | --- |
| M0 | 技术前提 PoC、工程骨架与 CI 门禁 | F1、F5、F12、F14、F15 的前提 | 两份规划获批合入 | 7.1–15.2 / 7.1–15.2 小时 | 架构 §8 三项通过，构建两次，质量检查生效 | 是 |
| M1 | 登录、项目、任务、设置与助手外框 | F1、F2、F5、F12、F14、F15 | M0 | 6.4–13.4 / 5.1–10.8 小时 | 两组织互不可见，三种入口同判，重试仅一份结果 | 是 |
| M2 | 企业资料、历史库与本机 OCR | F2、F4、F13、F15 | M1 | 6.5–13.6 / 5.3–11.2 小时 | 五类资料与两种历史来源可区分，未复核、未清洗或失效项零召回 | 是 |
| M3 | 拆解、选包、补遗和阶段 1 | F2、F3、F5、F6、F12、F15 | M2 文件处理 | 7.4–15.4 / 5.6–11.8 小时 | 六表可追溯，错包为零，补遗增量可复核，批量误确认为零 | 是 |
| M4 | 阶段 2 匹配、裁决和报价 | F5、F7、F12、F13、F14 | M2 资料、M3 条款 | 7.5–15.6 / 5.4–11.4 小时 | F7 全部断言通过，红项无静默放行，导入错误零写入 | 是 |
| M5 | 阶段 3–4 大纲、正文与版本 | F5、F8、F9、F12 | M4 确认 | 6.7–14.2 / 5.1–11 小时 | 评分项覆盖 100%，必答齐全，空标题 0，四表同源，回滚留痕 | 是 |
| M6 | 阶段 5 整本排版与草稿 | F5、F9、F10 | M5 正文基线 | 6.7–14.2 / 5.4–11.6 小时 | 正文增删 0 字，附件齐序，篡改一字必拦截 | 是 |
| M7 | 阶段 6 终审、导出、归档与本地交付 | F2、F5、F10–F15，回归 F1–F15 | M6 成品证明 | 10.5–22.6 / 8.9–19.4 小时 | 五检与双格式通过，完成本地全量回归，交付可复现试用版 | 是 |

各批在前置合入后独立验证，统一运行 `make lint`、`make test`、`make build`，未完成的后续功能不开放。每次只合一批，顺序复用 `feat/bid-workbench-v1`。M0 任一关键项失败或未验证，按[架构 §8](bid-workbench-v1.architecture.md#8-首步-poc-验证清单与回退门禁)暂停并处理。

**基线为 3 个对话岗位，另列 5 岗协作情景。** 每个岗位对本需求只保留一个同名对话，项目负责人在 S3 对话看总进度。当前已有 S3、S4、S5，前端和后端是拟增的两个独立岗位，尚未开设或派工。下表是职责计划，新增岗位到位并明确目录权限前由 S3 亲自承担前后端工作。

| 岗位 | 负责什么 | 交给下一岗的结果 |
| --- | --- | --- |
| S3 构建负责人 | 定接口、写核心规则和跨模块用例，维护 `apps/contracts/`、后端 `domain/`、本地环境与质量检查，整合提交 | 每批同一套接口样例、规则单测、可复现的本地版本与变更清单 |
| 前端 Agent（拟增） | `apps/web/` 页面、交互、状态提示、请求适配及 `tests/e2e/`，按原型检查两种桌面宽度和三态主题 | 用样例先跑通页面，再替换为真实本地接口，提交浏览器回归结果 |
| 后端 Agent（拟增） | `apps/api/` 的接入、编排、适配，`db/`、技能、文件处理和对应集成测试 | 本地 API、迁移、权限用例及任务重试证据。决策和金额调用 S3 领域函数 |
| S4 测试与评测 | 每批独立复测，M7 在干净环境重新走全流程 | 按 F1–F15 给出结果、复现步骤与未通过项，交 S3 修复后复测 |
| S5 评审与发布 | 逐批审查质量、权限与合规，核对本地验收记录，负责后续发布 | 评审结论、版本与回滚清单。获得本地通过记录前不得部署阿里云 |

<details>
<summary>展开 81 项 AI 开发任务、修改轮次、验证与并行计算依据</summary>

**小时估算明细**

以可独立验收的改动为单位，同一任务可跨多个文件，含对应测试。下表每个顿号分隔一项，带「加测」的任务需要额外一轮针对边界或适配差异的修改。合计 81 项首轮生成、116 轮局部修改，联调后另预留 16 轮修复。未按文件行数或人工工期折算。

| 批次 | S3 先定契约和样例 | S3 领域与工程 | 前端 | 后端 |
| --- | --- | --- | --- | --- |
| M0 | 隔离环境及接口样例 | 四层边界与门禁（加测）、工具守卫与离线（加测） | 最小插件（加测）、锚点预览（加测） | 运行时与锁版（加测）、容量测量（加测） |
| M1 | 身份与项目契约、任务与助手契约 | 状态转换（加测）、权限与审计规则 | 登录与外框、项目与切换、设置与助手（加测） | 认证私桶与行策略（加测）、项目与阶段、持久任务（加测）、台账与设置 |
| M2 | 资料与历史契约 | 证书与缺页、清洗与索引资格（加测） | 资料树与上传、双栏复核、历史筛选与预览 | 解析与 OCR（加测）、资料版本、历史入库、向量索引（加测） |
| M3 | 拆解与复核契约 | 选包与硬扫（加测）、补遗去重（加测）、候选与脱敏 | 上传选包、六表与解读（加测）、原文与差异（加测） | 文件坐标（加测）、切章与范本（加测）、抽取与确认、补遗版本（加测） |
| M4 | 匹配与报价契约 | 资格与业绩（加测）、评分与偏离（加测）、金额与基准价（加测）、裁决与联动 | 五组对照、编辑与导入（加测）、裁决与重算 | 召回与解释、表格导入（加测）、报价存取与重算、审计与复核 |
| M5 | 章节与版本契约 | 覆盖与必答、确定性表格（加测）、版本与冲突 | 大纲编辑、分区与插入（加测）、占位与回滚 | 目录与绑定、草稿生成与隔离（加测）、快照与恢复 |
| M6 | 排版与证明契约 | 装配顺序、正文检验（加测）、附件校验 | 版式与预览（加测）、定位与草稿 | 套打与拼装（加测）、转换与抽取（加测）、证明与存储 |
| M7 | 终审与归档契约 | 五检与雷区（加测）、放行与豁免（加测）、归档策略 | 终审回跳、格式与导出、归档与演练 | 简报与审计、导出快照（加测）、归档与重试、演练启动与重置 |

**AI 阅读、生成和修改。** 每批 S3 阅读规格、既有实现与接口差异 0.3–0.6 小时，S4、S5 各读变动与证据 0.1–0.2 小时。五岗情景 M1 起前后端各增加 0.2–0.4 小时读契约。每项先生成失败用例、实现及配套文件，合计估 0.2–0.4 小时。根据局部检查结果每轮定位和修改估 0.1–0.2 小时，普通任务 1 轮，加测任务 2 轮。另计联调后修复，不把测试程序运行当成生成时间。

| 批次 | 首稿项数 / 局部修改轮 / 联调修复轮 | 3 岗阅读 | 5 岗增读 | 生成 | 局部修改 | 联调后修复 | 增岗交接 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M0 | 7 / 13 / 2 | 0.5–1 | 0 | 1.4–2.8 | 1.3–2.6 | 0.2–0.4 | 0 |
| M1 | 11 / 15 / 1 | 0.5–1 | 0.4–0.8 | 2.2–4.4 | 1.5–3 | 0.1–0.2 | 0.2–0.4 |
| M2 | 10 / 13 / 2 | 0.5–1 | 0.4–0.8 | 2–4 | 1.3–2.6 | 0.2–0.4 | 0.2–0.4 |
| M3 | 11 / 18 / 2 | 0.5–1 | 0.4–0.8 | 2.2–4.4 | 1.8–3.6 | 0.2–0.4 | 0.2–0.4 |
| M4 | 12 / 17 / 2 | 0.5–1 | 0.4–0.8 | 2.4–4.8 | 1.7–3.4 | 0.2–0.4 | 0.2–0.4 |
| M5 | 10 / 13 / 2 | 0.5–1 | 0.4–0.8 | 2–4 | 1.3–2.6 | 0.2–0.4 | 0.2–0.4 |
| M6 | 9 / 13 / 2 | 0.5–1 | 0.4–0.8 | 1.8–3.6 | 1.3–2.6 | 0.2–0.4 | 0.2–0.4 |
| M7 | 11 / 14 / 3 | 0.5–1 | 0.4–0.8 | 2.2–4.4 | 1.4–2.8 | 0.3–0.6 | 0.2–0.4 |
| 合计 | 81 / 116 / 16 | 4–8 | 2.8–5.6 | 16.2–32.4 | 11.6–23.2 | 1.6–3.2 | 1.4–2.8 |

**联调、验证与本地部署。** 下表前六列时长为主动操作。S3 联调每条主流程含一条失败路径，按 2–4 组各 0.2–0.4 小时，M2、M5 另计 0.1–0.2 小时核对数据。每批预留两次检查启动和结果整理，每次 0.1–0.2 小时。S4 按矩阵分组复测，S5 核对代码、隔离与证据，按每组 0.1–0.2 小时估计。M7 增加全链路、页面、性能、恢复和归档回归，另计 S3 准备干净试用库、启动、导入脱敏样本和交付清单。

| 批次 | S3 联调 | 启动与整理 | S4 测试 | S4 修后复测 | S5 评审 | S3 本地部署 | 等构建 | 等测试与复测 | 等本地启动 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0 | 0.6–1.2 | 0.2–0.4 | 0.4–0.8 | 0.2–0.4 | 0.3–0.6 | 0 | 0.8–2 | 1.2–3 | 0 |
| M1 | 0.4–0.8 | 0.2–0.4 | 0.4–0.8 | 0.2–0.4 | 0.2–0.4 | 0 | 0.3–0.8 | 0.4–1.2 | 0 |
| M2 | 0.5–1 | 0.2–0.4 | 0.5–1 | 0.3–0.6 | 0.3–0.6 | 0 | 0.3–0.8 | 0.4–1.2 | 0 |
| M3 | 0.6–1.2 | 0.2–0.4 | 0.6–1.2 | 0.3–0.6 | 0.3–0.6 | 0 | 0.3–0.8 | 0.4–1.2 | 0 |
| M4 | 0.6–1.2 | 0.2–0.4 | 0.6–1.2 | 0.3–0.6 | 0.3–0.6 | 0 | 0.3–0.8 | 0.4–1.2 | 0 |
| M5 | 0.5–1 | 0.2–0.4 | 0.5–1 | 0.3–0.6 | 0.3–0.6 | 0 | 0.3–0.8 | 0.6–1.8 | 0 |
| M6 | 0.6–1.2 | 0.2–0.4 | 0.6–1.2 | 0.3–0.6 | 0.3–0.6 | 0 | 0.3–0.8 | 0.6–1.8 | 0 |
| M7 | 0.8–1.6 | 0.2–0.4 | 1.2–2.4 | 0.6–1.2 | 0.5–1 | 0.5–1 | 0.5–1.2 | 1.5–4 | 0.3–1 |
| 合计 | 4.6–9.2 | 1.6–3.2 | 4.8–9.6 | 2.5–5 | 2.5–5 | 0.5–1 | 3.1–8 | 5.5–15.4 | 0.3–1 |

后三列只计无人操作且阻塞下一步的机器时间，共 8.9–24.4 小时。M0 含两次干净构建及两组限额试验。M1–M4 为增量构建、单元、接口和浏览器检查各一轮加修后重跑。M5–M6 增加文档生成与逐字复验。M7 含完整构建、全量回归和试用机冷启动。未假定缓存必然命中。每批超出预留修复轮次须继续复测并更新剩余时间。

**并行核算（小时）。** 先读上下文并由 S3 定契约。下表四列任务时长均含生成与局部修改。三岗由 S3 顺序完成四列。五岗在 M1 起按「契约 + 最大值（领域、前端加读、后端加读）+ S3 交接」排，交接按每批 0.2–0.4 小时，额外阅读每岗单独计入该岗。M0 共用一套隔离环境，两种情景均顺序验证。下表并行段不含契约、交接，M0 该列按顺序合计。

| 批次 | 契约 | 领域与工程 | 前端 | 后端 | 并行段历时 | 3 岗累计工时 | 5 岗累计工时 | 3 岗净历时 | 5 岗净历时 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0 | 0.3–0.6 | 0.8–1.6 | 0.8–1.6 | 0.8–1.6 | 2.4–4.8 | 5.1–10.2 | 5.1–10.2 | 7.1–15.2 | 7.1–15.2 |
| M1 | 0.6–1.2 | 0.7–1.4 | 1–2 | 1.4–2.8 | 1.6–3.2 | 5.7–11.4 | 6.3–12.6 | 6.4–13.4 | 5.1–10.8 |
| M2 | 0.3–0.6 | 0.7–1.4 | 0.9–1.8 | 1.4–2.8 | 1.6–3.2 | 5.8–11.6 | 6.4–12.8 | 6.5–13.6 | 5.3–11.2 |
| M3 | 0.3–0.6 | 1.1–2.2 | 1.1–2.2 | 1.5–3 | 1.7–3.4 | 6.7–13.4 | 7.3–14.6 | 7.4–15.4 | 5.6–11.8 |
| M4 | 0.3–0.6 | 1.5–3 | 1–2 | 1.3–2.6 | 1.5–3 | 6.8–13.6 | 7.4–14.8 | 7.5–15.6 | 5.4–11.4 |
| M5 | 0.3–0.6 | 1–2 | 1–2 | 1–2 | 1.2–2.4 | 5.8–11.6 | 6.4–12.8 | 6.7–14.2 | 5.1–11 |
| M6 | 0.3–0.6 | 1–2 | 0.7–1.4 | 1.1–2.2 | 1.3–2.6 | 5.8–11.6 | 6.4–12.8 | 6.7–14.2 | 5.4–11.6 |
| M7 | 0.3–0.6 | 1.1–2.2 | 0.9–1.8 | 1.3–2.6 | 1.5–3 | 8.2–16.4 | 8.8–17.6 | 10.5–22.6 | 8.9–19.4 |
| 合计 | 2.7–5.4 | 7.9–15.8 | 7.4–14.8 | 9.8–19.6 | 12.8–25.6 | 49.9–99.8 | 54.1–108.2 | 58.8–124.2 | 47.9–102.4 |

两种情景都在开发汇合后顺序完成本地联调、运行检查、S4 测试、责任岗修复、复测与 S5 评审，再交下一批。M7 先部署本地候选版再做最终复测。累计工时相加各岗主动时间，净历时只加关键路径和机器等待。同岗任务不重叠，跨批不抢跑。额外协作的工时只计一次，联调由 S3 单岗串起，其他岗在复现问题后分段修复。以 M1 下界为例，三岗 5.7 小时主动操作加 0.7 小时机器等待。五岗仅在核心、前端、后端三段取最大值，后端 1.4 小时加阅读 0.2 小时决定汇合时间，最后合计 5.1 小时。

**如何校准。** 获批后 M0 逐项记录起止时间、实际生成和修改轮次、构建冷暖缓存、机器排队、检查失败和复测时长。扣除人工等待，按岗位还原不重叠的执行区间，先用实测替换 M0 并更新后续同类任务。M1 首次完整联调后，再按普通和加测两类分别用实际单项耗时范围乘剩余任务数，重算各批最长并行段。样本不足保留区间，披露偏差和未验证条件，不压缩检查项目。

</details>

---

## 会变动的文件

本 PR 仅新增本文件 `plans/bid-workbench-v1.plan.md` 和 [技术架构](bid-workbench-v1.architecture.md)（`plans/bid-workbench-v1.architecture.md`）。基线为 [意图](../intent/bid-workbench-v1.md)、[获批规格](../specs/bid-workbench-v1.spec.md) 与 [交互原型](../specs/prototypes/bid-workbench-v1/index.html)。一期权限按规格 §10 的第 7、10 项执行，同组织内部成员共用，跨组织始终隔离。

<details>
<summary>展开按四层和批次分组的实施文件清单</summary>

下列均为实现阶段相对仓库根目录的拟用路径，按首次引入批次列出，后续同职责修改复用原文件。`AGENTS.md` 更新命令和架构摘要，`.env.example` 只列变量名。技能按编排用例挂载，独立存放。目录与准入规则见[四层职责](bid-workbench-v1.architecture.md#1-系统总览与目录分层)。

- **工程与门禁配置**：
  - M0 `apps/api/main.py`、`AGENTS.md`、`compose.yaml`、`.env.example`、`scripts/dev/test-app.sh`、`scripts/dev/lint-app.sh`、`scripts/dev/build-app.sh`、`scripts/dev/measure.sh`、`scripts/dev/check_dependencies.py`、`scripts/dev/check_limits.py`、`apps/web/Dockerfile`、`apps/web/package.json`、`apps/web/pnpm-lock.yaml`、`apps/web/tsconfig.json`、`apps/web/eslint.config.mjs`、`apps/web/prettier.config.mjs`、`apps/web/harness.lock`、`apps/web/cordis.patch.yml`、`apps/api/Dockerfile`、`apps/api/pyproject.toml`、`apps/api/uv.lock`、`apps/contracts/openapi.json`、`apps/web/playwright.config.ts`
  - M1 `scripts/dev/init_account.py`
  - M7 `scripts/dev/demo.sh`、`scripts/dev/local_acceptance.md`

- **数据库与迁移（`db/`）**：
  - M1 `db/schema/01_identity.sql`、`db/schema/02_projects.sql`、`db/schema/03_jobs_audit.sql`、`db/schema/04_storage.sql`、`db/migrations/001_core.sql`
  - M2 `db/schema/05_library.sql`、`db/schema/06_rules.sql`、`db/migrations/002_library.sql`
  - M3 `db/schema/07_tenders.sql`、`db/migrations/003_tenders.sql`
  - M4 `db/schema/08_matching.sql`、`db/migrations/004_matching.sql`
  - M5 `db/schema/09_sections.sql`、`db/migrations/005_sections.sql`
  - M6 `db/schema/10_layout.sql`、`db/migrations/006_layout.sql`
  - M7 `db/schema/11_review.sql`、`db/migrations/007_review.sql`

- **后端 · 接入层（`routers`）**：
  - M0 `apps/api/routers/health.py`、`apps/api/routers/preview.py`、`apps/api/routers/schemas.py`
  - M1 `apps/api/routers/sessions.py`、`apps/api/routers/projects.py`、`apps/api/routers/jobs.py`、`apps/api/routers/settings.py`、`apps/api/routers/errors.py`、`apps/api/routers/assistant.py`、`apps/api/routers/tasks.py`
  - M2 `apps/api/routers/assets.py`、`apps/api/routers/history.py`
  - M3 `apps/api/routers/tenders.py`、`apps/api/routers/addenda.py`
  - M4 `apps/api/routers/matches.py`、`apps/api/routers/prices.py`
  - M5 `apps/api/routers/outlines.py`、`apps/api/routers/sections.py`
  - M6 `apps/api/routers/layouts.py`
  - M7 `apps/api/routers/reviews.py`、`apps/api/routers/exports.py`

- **后端 · 编排层（`services`）**：
  - M0 `apps/api/services/preview.py`
  - M1 `apps/api/services/projects.py`、`apps/api/services/jobs.py`、`apps/api/services/audit.py`、`apps/api/services/settings.py`、`apps/api/services/sessions.py`、`apps/api/services/workflow.py`、`apps/api/services/outbound.py`
  - M2 `apps/api/services/uploads.py`、`apps/api/services/library.py`、`apps/api/services/history.py`、`apps/api/services/retrieval.py`
  - M3 `apps/api/services/tenders.py`、`apps/api/services/addenda.py`、`apps/api/services/skills.py`、`bidding-skills/tender-clause-extract/SKILL.md`
  - M4 `apps/api/services/matching.py`、`apps/api/services/decisions.py`、`apps/api/services/imports.py`、`bidding-skills/gap-remediation-advisor/SKILL.md`、`bidding-skills/deviation-table-draft/SKILL.md`
  - M5 `apps/api/services/outline.py`、`apps/api/services/sections.py`、`bidding-skills/outline-planner/SKILL.md`、`bidding-skills/section-draft-writer/SKILL.md`、`bidding-skills/consistency-and-placeholder-scan/SKILL.md`
  - M6 `apps/api/services/layout.py`
  - M7 `apps/api/services/review.py`、`apps/api/services/export.py`、`bidding-skills/supervisor-review-brief/SKILL.md`

- **后端 · 核心领域层（`domain`）**：
  - M0 `apps/api/domain/anchors.py`、`apps/api/domain/ports.py`
  - M1 `apps/api/domain/workflow.py`、`apps/api/domain/errors.py`
  - M2 `apps/api/domain/certificates.py`、`apps/api/domain/contracts.py`、`apps/api/domain/clean_blocks.py`
  - M3 `apps/api/domain/clauses.py`、`apps/api/domain/changes.py`、`apps/api/domain/redaction.py`
  - M4 `apps/api/domain/eligibility.py`、`apps/api/domain/scoring.py`、`apps/api/domain/pricing.py`、`apps/api/domain/decisions.py`
  - M5 `apps/api/domain/coverage.py`、`apps/api/domain/tables.py`、`apps/api/domain/versions.py`
  - M6 `apps/api/domain/assembly.py`、`apps/api/domain/verify_text.py`
  - M7 `apps/api/domain/consistency.py`、`apps/api/domain/review.py`、`apps/api/domain/waivers.py`

- **后端 · 数据与适配层（`repositories` / `clients`）**：
  - M0 `apps/api/clients/documents/preview.py`、`apps/api/clients/documents/Dockerfile`
  - M1 `apps/api/clients/auth.py`、`apps/api/clients/storage.py`、`apps/api/repositories/projects.py`、`apps/api/repositories/jobs.py`、`apps/api/repositories/audit.py`、`apps/api/repositories/settings.py`、`apps/api/repositories/outbound.py`、`apps/api/repositories/workflow.py`
  - M2 `apps/api/clients/documents/parse.py`、`apps/api/clients/documents/ocr.py`、`apps/api/repositories/library.py`、`apps/api/repositories/history.py`、`apps/api/repositories/vectors.py`、`apps/api/clients/embeddings.py`
  - M3 `apps/api/clients/documents/split.py`、`apps/api/clients/documents/templates.py`、`apps/api/clients/deepseek.py`、`apps/api/clients/offline.py`、`apps/api/repositories/tenders.py`
  - M4 `apps/api/clients/documents/import_sheet.py`、`apps/api/repositories/matches.py`、`apps/api/repositories/pricing.py`
  - M5 `apps/api/repositories/sections.py`
  - M6 `apps/api/clients/documents/assemble.py`、`apps/api/clients/documents/render.py`、`apps/api/repositories/layouts.py`
  - M7 `apps/api/repositories/decisions.py`、`apps/api/repositories/exports.py`、`apps/api/repositories/reviews.py`

- **前端（`apps/...`）**：
  - M0 `apps/web/src/index.ts`、`apps/web/src/ui/preview.ts`、`apps/web/src/application/openPreview.ts`、`apps/web/src/domain/anchor.ts`、`apps/web/src/adapters/client.ts`、`apps/web/src/adapters/guard.ts`、`apps/web/src/adapters/apiTypes.ts`、`apps/web/src/domain/ports.ts`、`apps/web/src/adapters/schemas.ts`
  - M1 `apps/web/src/ui/shell.ts`、`apps/web/src/ui/theme.css`、`apps/web/src/ui/projects.ts`、`apps/web/src/ui/workspace.ts`、`apps/web/src/ui/settings.ts`、`apps/web/src/ui/assistant.ts`、`apps/web/src/application/session.ts`、`apps/web/src/application/projects.ts`、`apps/web/src/application/jobs.ts`、`apps/web/src/domain/viewState.ts`、`apps/web/src/adapters/http.ts`、`apps/web/src/adapters/jobs.ts`、`apps/web/src/ui/login.ts`
  - M2 `apps/web/src/ui/upload.ts`、`apps/web/src/ui/library.ts`、`apps/web/src/ui/history.ts`、`apps/web/src/ui/ocr.ts`、`apps/web/src/application/library.ts`、`apps/web/src/application/history.ts`、`apps/web/src/adapters/uploads.ts`
  - M3 `apps/web/src/ui/decompose.ts`、`apps/web/src/ui/interpret.ts`、`apps/web/src/ui/addenda.ts`、`apps/web/src/application/interpret.ts`、`apps/web/src/adapters/preview.ts`、`apps/web/src/ui/tables.ts`
  - M4 `apps/web/src/ui/matching.ts`、`apps/web/src/ui/pricing.ts`、`apps/web/src/application/matching.ts`、`apps/web/src/application/imports.ts`、`apps/web/src/domain/priceInput.ts`
  - M5 `apps/web/src/ui/outline.ts`、`apps/web/src/ui/sections.ts`、`apps/web/src/application/outline.ts`、`apps/web/src/application/sections.ts`、`apps/web/src/domain/editorState.ts`
  - M6 `apps/web/src/ui/layout.ts`、`apps/web/src/application/layout.ts`、`apps/web/src/adapters/render.ts`
  - M7 `apps/web/src/ui/review.ts`、`apps/web/src/ui/exports.ts`、`apps/web/src/application/review.ts`、`apps/web/src/application/exports.ts`

- **测试（`tests/`）**：
  - M0 `tests/conftest.py`、`tests/test_poc.py`、`tests/test_guard.py`、`tests/test_contracts.py`、`tests/test_boundaries.py`、`tests/e2e/poc.spec.ts`、`tests/test_capacity.py`
  - M1 `tests/test_identity.py`、`tests/test_rls.py`、`tests/test_workflow.py`、`tests/test_jobs.py`、`tests/e2e/shell.spec.ts`、`tests/test_audit.py`
  - M2 `tests/test_uploads.py`、`tests/test_library.py`、`tests/test_history.py`、`tests/test_ocr.py`、`tests/test_retrieval.py`、`tests/e2e/library.spec.ts`
  - M3 `tests/test_tenders.py`、`tests/test_addenda.py`、`tests/test_anchors.py`、`tests/test_outbound.py`、`tests/e2e/interpret.spec.ts`
  - M4 `tests/test_risks.py`、`tests/test_pricing.py`、`tests/test_decisions.py`、`tests/test_rules.py`、`tests/e2e/matching.spec.ts`
  - M5 `tests/test_outline.py`、`tests/test_sections.py`、`tests/test_tables.py`、`tests/e2e/authoring.spec.ts`
  - M6 `tests/test_layout.py`、`tests/test_diff.py`、`tests/test_render.py`、`tests/e2e/layout.spec.ts`
  - M7 `tests/test_review.py`、`tests/test_export.py`、`tests/test_offline.py`、`tests/test_performance.py`、`tests/e2e/review.spec.ts`、`tests/e2e/offline.spec.ts`、`tests/e2e/visual.spec.ts`、`tests/test_archive.py`

</details>

---

## 工作顺序

| 批次 | 顺序及前置条件 | 前端任务 | 后端与 S3 任务 | 联调通过标志 |
| --- | --- | --- | --- | --- |
| M0 | 本机验证 | 最小插件、预览跳转 | 隔离、离线、资源测量和质量检查 | 两次干净构建，预览定位正确，越权被拒，容量有记录 |
| M1 | 基础服务，依赖 M0 | 登录、项目列表、工作区、助手和设置外框 | 组织隔离、项目、私桶、状态机、审计、任务 | 新建项目能续接任务，另一组织不能读取 |
| M2 | 共用文件处理，依赖 M1 | 企业资料、历史标书、扫描复核 | 上传校验、OCR、清洗、索引和版本 | 原件与复用块分离，删除旧版后检索失效 |
| M3 | 拆解，复用 M2 文件处理 | 上传、选包、六表、原文和补遗对照 | 坐标、条款、范本、增量差异 | 单份 PDF 核对和多包、补遗回归通过 |
| M4 | 匹配，依赖 M2 资料和 M3 条款 | 材料裁决、报价编辑及导入 | 资格、评分、限价、精确计算与重算 | 预设风险不漏，改价可追溯，旧确认失效 |
| M5 | 编写，依赖 M4 已确认输入 | 大纲、建议与正文分区、回滚 | 评分覆盖、套表、快照与并发冲突 | 漏项被挡，回滚可查，金额同源 |
| M6 | 排版，依赖 M5 正文基线 | A4 预览、附件与差异定位 | 整本拼装、转 PDF、逐段复验 | 一字变化即阻断，原件页序正确 |
| M7 终审 | 依赖 M6 成品证明 | 风险回跳、确认、导出与归档 | 五类终检、豁免留痕、不可变快照 | 红项阻断，整改或逐条豁免后双格式可核对 |
| M7 回归 | 本地总回归，依赖终审与导出 | 全流程及页面四态复测 | 干净启动、权限、任务恢复、性能和数据一致性 | S4 独立复跑，S5 审查，问题闭环后交负责人本地试用 |

**每批如何联调**

1. **先定输入输出。** S3 先列验收用例，按批次在 `apps/contracts/openapi.json` 固定请求、响应、状态、错误和脱敏样例。前后端只读同一版约定。字段变更由 S3 同步接口、生成类型和测试，不准一端私改。
2. **分开实现。** 前端用样例覆盖空、加载、错误、成功四态。后端先用测试库验证迁移、双组织权限、领域规则与异常。各岗限定目录，每个文件只有一个修改负责人，S3 统一集成。联调前核对提交号与契约版本，接口未定的部分不并行改写。由 S3 串行承担时仍按此顺序交付。
3. **接上本地真实服务。** 每批按总表中的联调、检查和复测预算安排。前端停用接口模拟，连接本地 API、数据库、私桶和队列，模型可走可辨识的离线模式。先走正常流程，再测拒绝访问、旧版本冲突、失败重试。以改价为例，输入数量后在 M4 先核对界面、数据库与计算结果。M5 接上四张表与人民币大写，M6、M7 再检查下游待复核和旧定稿放行失效。
4. **验证后交接。** S3 核对接口与实现无差异，运行静态检查、测试与构建。S4 独立复测，S5 评审。页面缺陷归前端，存储和接口缺陷归后端，规则与跨模块问题归 S3。修复后补回归证据，上一批未通过不得进入下一批。

每个里程碑单独开一个 PR。用独立 worktree，从最新 `origin/main` 建 `feat/bid-workbench-v1`。上一里程碑获批合并并清理旧 worktree 后，基于更新后的 main 重建同名分支，序号只写在 PR 标题中。每批先写验收测试，再实现并跑全量回归。数据库迁移随声明式 Schema 提交，同批验证空库与上一版本升级。偏离计划同提交更新本文，架构变化同 PR 更新架构文档并说明理由。代码合并后经后续 PR 将架构摘要补入 `AGENTS.md`「目录与架构」，全文保持一页。

**合并与部署分开控制。** 当前 `scripts/loop/route.py` 在功能或修复 PR 合并后会通知 S5 部署预发。首批代码合并前由 S3 与 S5 核实发布入口能在缺少负责人本地通过记录时停住。每批 PR 写明仅限本地，S5 先核对版本与放行记录。若现有自动化会直接上云，先交项目负责人处理流程配置，未解除风险前保留待合并状态。此规划不改受保护的路由、工作流或钩子。

### M0 · 技术 PoC 与骨架门禁（预估：7.1–15.2 / 7.1–15.2 小时）

按规格 §7.3 的窗口先验证构建、预览与安全，随后测容量，必要时延续至第 2 天，全部在本地隔离环境执行。将三项实测、锁定版本、资源规格和复现命令附在 M0 PR，门禁通过才进入 M1。

1. **构建与预览**。锁定[候选提交](bid-workbench-v1.architecture.md#2-技术栈与锁定版本)，干净环境构建两次，验证 `./client` lazy-CJS 自定义插件、从条款跳到 `ui-sidebar-documentpreview` 指定页/框及带水印回显。检查实际导出入口、包清单、锁文件，禁止漂移跟随上游分支。
2. **裁剪与离线**。逐项核对后端实际启用的插件、工具以及可达路由。用本地接收器验证 UI 和工具同一阶段校验，未登录、非白名单、未确认越阶段、文件内指令均被拒绝。模拟出站只允许脱敏字段，每一次有记录，断网、无密钥和主动离线均零模型请求。日志与报错无原文。守卫或记账失败就阻断外发。
3. **单机容量**。按已核实的目标机 CPU、内存上限在本地模拟，先测应用组，再叠加数据与检索服务。DSH、FastAPI、本机 OCR、带中文字体的 LibreOffice 同驻，计入本地 Supabase 等常驻开销。先单并发，再叠加两名内部用户操作、扫描与导出，记录各进程及整机内存峰值、队列等待、首个进度、耗时与失败次数。排队限流后须无 OOM、无任务丢失、满足规格 §8 的适用时限。结果逐项记录通过、失败或未验证。未取得目标规格仅报本地测量，不宣称目标容量通过。缺口先由团队核实，云上实测只能在负责人本地验收通过后进行。
4. **工程骨架。** 建前后端四层目录、依赖约束与接口样例，先验证一条违规依赖能被拦下，再接入 Ruff、mypy、ESLint、tsc 和体量检查。把业务 Lint、测试和构建接入 `scripts/dev/` 三个可执行入口，补 `AGENTS.md` 命令。构建或资源阻断时先缩减非必要插件、错峰处理，重测仍失败则带证据提交 §7.1 方案 B 回退评估，交负责人决策。安全边界不可降级。
5. **完成标志与命令**：`scripts/dev/measure.sh` 输出三项验证证据，`make lint && make test && make build` 全通过。M0 只证明最小链路和限定负载，完整业务性能在 M7 验收。

### M1 · 登录后新建项目并安全续接任务（预估：6.4–13.4 / 5.1–10.8 小时）

接入 Supabase Auth、组织成员、私有存储、五态状态机、审计和持久队列。建号、停用和重置只走受控管理路径。先打通双组织测试，再接入 P0、P1、P4 外框、P5 操作与外发记录和后台任务。项目支持搜索、筛选、六段进度、风险计数、倒计时与切换。接入单一助手的对话/任务区、只读状态与离线提示条，未交付的技能保持不可用。

1. 先写能复现未登录访问、组织隔离和非法阶段转换的失败测试，再实现领域规则。
2. 后端按契约接入双组织访问策略，打通会话、项目、队列与设置，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。登录失败后重试，创建项目并刷新。
4. **完成标志与命令**：`make lint && make test && make build` 通过。未登录只能访问登录和健康检查。同组织可共享，另一组织无法读取项目、文件或任务。M2 建索引后补测向量隔离。手点、直达 URL、助手都不能越级。刷新、取消、重启再试只生成一次业务结果。后续每次加表和路由都扩充同一套隔离用例。

### M2 · 企业知识库与历史投标书冷启动（预估：6.5–13.6 / 5.3–11.2 小时）

共用上传校验、锚点解析和本机 OCR。P2 按企业信息与证照、资质与检测报告、业绩合同、供应商与产品参数、公共方案与模板分组。低于 85% 的字段标黄，左原件右字段复核，确认才进有效索引。证书默认提前 60 天提示，合同核对盖章、签订日期与供货范围页。P3 实现历史上传、双来源与投标结果筛选、统计、改标记、预览与删除。按章清洗旧甲方、旧项目名与编号、报价、日期，验证后才可检索。P5 先接开放参数与知识库重算。

1. 先写能复现证书到期边界、缺页与历史内容清洗的失败测试，再实现领域规则。
2. 后端按契约接入本机解析、资料版本、清洗和检索，同步限定可召回状态，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。复核扫描件，更新资料并查历史块。
4. **完成标志与命令**：`make lint && make test && make build` 通过。84.99% 与 85% 分界明确，证书过期、临期、缺页可追溯。覆盖、更新和删除须二次确认、写审计，旧索引失效并切走已删详情。历史原件和可复用块分离，清洗存疑的块不能进入召回结果。

### M3 · 新建、选包、拆解和阶段 1 确认（预估：7.4–15.4 / 5.6–11.8 小时）

上传置顶，元数据选填。解析后人工选一个包，保留公共条款，硬扫星号、否决词、金额日期及表格。分章抽取只补候选，按包、来源锚点与约束去重。落项目卡、红线、评分、资格、供货参数和第六章官方范本六张底表。P4 按原型 12 板块展示，点击章/条/页定位高亮。补遗按原版本增量比较，保留差异和旧锚点，重开受影响确认，联动下游。

1. 先写能复现跨包污染、低置信度误确认和重复补遗的失败测试，再实现领域规则。
2. 后端按契约接入任务到选包的检查点、六表、锚点与确认历史，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。在预览中定位原文，更正字段，刷新核对更正、原件与审计。
4. **完成标志与命令**：`make lint && make test && make build` 通过。两包数据隔离，原型第二包限价 165 万、报价 148 万仅作交互回归。批量确认限非关键且置信度 ≥85% 的项，红项和低置信度项逐条核对。重复导入同一补遗不重复建条款，过期任务不覆盖新版本。

### M4 · 阶段 2 排雷、报价与四选一（预估：7.5–15.6 / 5.4–11.4 小时）

先用配套样本写「证明」中 F7 表的断言。按废标红线、资格与资质、评分项、技术参数、报价与零整比五组左右对照，规则先算，按组织向量与关键词召回，只有红黄缺口可请求解释。网页和 CSV/XLSX/XLS 共用字段、单位和精度校验，显示行级错误与变更预览，确认后整批入库。补素材后重算，查历史可选清洗块，暂不响应至少 8 字理由并转终审，人工说明只作记录。对价格和取舍逐项留痕。P5 保存参数后按版本重算知识库和进行中项目。

1. 先写能复现资格与业绩重复计分、超限和人工说明误放行的失败测试，再实现领域规则。
2. 后端按契约接入资料与条款匹配、定价、导入事务和审计，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。先改一笔单价，再导入一份含错行的表格。
4. **完成标志与命令**：`make lint && make test && make build` 通过。离线断言全部通过，绿项零请求。说明或复用历史后红项仍在。超限、规则重算结果变化或上游补件触发相应复核，报价与后续表格同源。重算失败可重试，旧结果不得当作新结果用于定稿。

### M5 · 阶段 3–4 锁定大纲与人工正文（预估：6.7–14.2 / 5.1–11 小时）

锁定第六章一级目录。二三级节点可增删、改名、调序、绑定材料及评分项。按去重后的评分项集合计算覆盖，缺项可定位。文字章只取已确认引用与清洗通过的历史块 Top-3，建议流入独立草稿区，人工逐段追加或二次确认覆盖。缺数据写黄色 `【待补充：说明】` 并支持清单跳转。官方范本按字段套打，四种表格由后端渲染。每次保存创建新版本，回滚复制旧内容为新版本，重新逐章确认。

1. 先写能复现重复覆盖、并发写入和金额漂移的失败测试，再实现领域规则。
2. 后端按契约接入大纲、模板、章节、快照和模型建议的隔离写入，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。删章、恢复旧版，核对正文与助手建议互不覆盖。
4. **完成标志与命令**：`make lint && make test && make build` 通过。漏一评分项、缺必答章或空标题均挡住阶段 4。晚到的建议不覆盖手改正文。并发保存报告冲突，回滚保留旧版并标黄下游。改数量或单价后，表格、大写与总价一致，缺值不能猜填。

### M6 · 阶段 5 排版与逐字复验（预估：6.7–14.2 / 5.4–11.6 小时）

冻结已确认的章节、确定性表格和附件版本。按架构 §5 拼装 DOCX，提供页面、字体、行距、签章位与 A4 三区预览。样式建议只能更改版式。重新抽取成品文本，与阶段 4 基线逐段比对并展示差异位置。草稿二次确认后导出，逐页加「草稿-仅供内部核对」水印。

1. 先写能复现漏字、漏附件与段落换序的失败测试，再实现领域规则。
2. 后端按契约接入冻结版本、拼装、复验、转换队列和证明存储，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。切换版式并点开差异，检查预览和附件顺序。
4. **完成标志与命令**：`make lint && make test && make build` 通过。仅换版式正文零差异，篡改一字、调换段序、漏一个表格单元格或缺附件均拦截并定位。改排版参数触发阶段 6 待复核，转换失败可从检查点续跑。

### M7 · 阶段 6 终审、导出与归档（预估：10.5–22.6 / 8.9–19.4 小时）

跑齐五类终检，生成一页简报和待处理、高风险、已闭环、遗留问题四项统计。问题可回跳整改再返回终审。先检查阶段 1–5、Diff、扫描版本和至少一种导出格式。红项须逐条整改或人工填写至少 8 字豁免理由并二次确认。豁免绑定本次问题和版本，导出首页附《未闭环风险自查提示页》。文件、审计和不可变快照均就绪才可下载。完成定稿后支持二次确认归档，区分线下已投与中止弃标。接通无密钥演练和全链路回归。

1. 先写能复现豁免过期、少选格式和重复发布的失败测试，再实现领域规则。
2. 后端按契约接入版本化终检、决定、快照与归档事务，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。试红项回跳、双格式选择和归档，串起完整本地试用。
4. **完成标志与命令**：`make lint && make test && make build` 通过。另用 `scripts/dev/demo.sh` 在独立演练库复现，不重置其他数据。上游变动立即使旧放行失效。重复导出请求不重复生成快照，失败不暴露半成品。DOCX/PDF 单选和双选均验证首页、正文、表格及附件。中止项目退出活跃列表和切换器，不进历史库。提交 S4 复测材料与 S5 评审清单，最终交标由人操作。

**本地交付与负责人集中验收**

**交付条件。** M0–M7 全部完成。S3 将候选版本按锁定依赖部署在项目负责人的本地环境，提供仅本机访问的入口、脱敏演练数据、一页操作清单与版本号。S4 在相同版本复跑 F1–F15、双组织隔离、离线演练和异常恢复。S5 完成评审。缺项、影响使用或保密的问题先由团队修复并复测，不让负责人逐批试用。

**一次试用，一个项目。** 全程使用脱敏样本，不用生产凭据。由团队提前准备同源可检索 PDF、企业资料和历史方案块，保留空白项目让负责人亲自创建。

1. 上传招标文件，核对 488 万元限价、第五章 `*1` 与 `*3` 和第六章表 5.1 的关联。点击出处，查看页码、高亮和水印。试一次批量确认，确保红项与低置信度项仍需逐条确认。更正一个提取字段后刷新，核对改动保留且原件不变。
2. 核对过期证书、缺页合同及历史材料。改一个报价分项，检查合计、人民币大写和后续表格。逐步通过大纲、正文、附件与排版，核对正文零字变化。
3. 试一次带未处理红项的定稿导出，应被阻断。按提示整改或逐条人工豁免后再导出 Word 和 PDF。检查有豁免时的风险首页、原件页序、金额与归档记录。

**本地通过才上云。** 负责人在需求对话或事项中明确确认该版本本地通过，记录版本、日期、结论和遗留项。失败则留在本地，S3 修复、S4 全量回归，负责人只复核受影响部分并确认修订版。未回复、仅合并 PR、团队自测通过都不能放行。确认后由 S5 将同一版本部署至阿里云预发，复测后另请负责人授权生产。期间新增费用、变化的数据边界或整体技术方案先单独报批。

---

## 风险

| 编号 | 风险描述 | 可能弄坏什么 | 严重度（高/中/低） | 兜底与回滚措施 | 已排除的备选方案及原因 |
| --- | --- | --- | --- | --- | --- |
| R1 | 插件无法裁剪或单机内存不足（最高风险） | 助手可能越权或解析、导出中断 | 高 | 干净重建、核对工具清单和模拟出站、限额并发试验。失败停在 M0，保留独立 API 与隔离用例 | 先验证已批 DSH。自研 Next.js 增加对话与预览成本，仅作为待决回退。云 OCR 会让原图外发 |
| R2 | 代码合并触发提前部署 | 本地未验收的版本进入云端 | 高 | 首次合并前复核 S5 放行条件，缺记录、版本不符或验收未通过均停在本地 | PR 审批与负责人本地试用分别留证，不把合并事件当作上云许可 |
| R3 | 错误选包、补遗或规则版本 | 过期要求仍显示合规 | 高 | 保留锚点和输入版本，按包回放差异。找不到唯一映射时标黄人工确认。配置恢复上一有效版本并重算 | 保留关系约束、硬扫与参数白名单。自由公式和纯模型判断无法稳定重放 |
| R4 | 权限或历史清洗遗漏 | 原件越界或旧项目内容混入新标书 | 高 | 双组织用例覆盖私桶、下载、检索、任务与助手。清洗失败隔离，撤下索引再重建，外发失败关停模型通道 | 沿用单库和本机处理，避免图数据库双写与未清洗片段共享 |
| R5 | 并发覆盖、舍入误差或转换丢字 | 人工正文丢失、报价不一致、成品失真 | 高 | 章节版本冲突拒写，按旧版重建新快照。逐项重算价格，逐段对比成品，失败保留最后一个通过版本供核对 | 采用版本快照与确定性表格，避免全文自由重写和浮点累计误差 |
| R6 | 终审后修改或重复请求 | 过期放行、重复归档或误发半成品 | 高 | 绑定输入版本与请求标识，发布前再校验，失败产物隔离，旧快照只读。迁移先增后切，预发验证备份恢复，回退应用时保留审计与已定稿文件 | 仅依赖界面禁用按钮或成功提示无法约束并发与重试 |
| R7 | 前后端岗位未就绪或接口不同步 | 计划延期、重复修改 | 中 | 先按现有 3 岗排，接口变更同步样例与类型，按批重估 | 排除多岗同时修改同一文件，避免合并覆盖和责任不清 |

---

## 证明

### 1. 需求验收追溯矩阵

以下均为**实现后的验收目标**。只使用 `sample_data/` 脱敏输入。轻量冒烟用 `tender_sample_01.md` 和 `company_qualifications_sample.json`。主回归用 `tender_sample_02_uav_grid_desensitized.md` 和 `bidder_profile_uav_grid_sample.json`。测试态将同一内容转换为所需文档、图片和表格，产物放临时目录。Markdown 与 JSON 只经测试入口读入，不扩展生产上传白名单。

每项列出主要路径，相关文件见上方清单。每批附失败用例、修复后结果、截图或结构化差异证明，禁止附真实业务原文。

| Spec 需求编号 | 实现模块 | 自动化测试文件与关键断言 | 界面 / 原型对照点 |
| --- | --- | --- | --- |
| F1 | M1 会话、组织策略 | `tests/test_identity.py`、`tests/test_rls.py`、`tests/e2e/shell.spec.ts`。停用即失效，跨组织读写、关联、签名及检索均拒绝 | P0 登录、P1 失效跳转 |
| F2 | M1 项目、M2 历史库、M3 新建、M7 归档 | `tests/test_history.py`、`tests/test_archive.py`、`tests/test_retrieval.py`、`tests/e2e/shell.spec.ts`。双来源、三种投标结果筛选，旧实体清洗后方可召回，重复归档仅一次，弃标不入库 | P1 搜索、六段进度和倒计时，P3 预览、筛选及删除 |
| F3 | M3 拆解与补遗 | `tests/test_tenders.py`、`tests/test_addenda.py`、`tests/test_anchors.py`。六表齐全，包间隔离，差异只重开受影响确认，重复导入幂等 | P4 选包、六表及补遗对照 |
| F4 | M2 企业库与 OCR | `tests/test_uploads.py`、`tests/test_library.py`、`tests/test_ocr.py`、`tests/e2e/library.spec.ts`。五类上传入口边界，84.99% 标黄，85% 不按低置信处理，未复核不索引 | P2 五分类、左原件右字段、临期和缺页 |
| F5 | M1–M7 阶段门禁 | `tests/test_workflow.py`、`tests/test_guard.py`。五态穷举，UI、URL、API 与助手判定一致，改上游触发待复核 | P4 未解锁提示、回跳与逐级重确认 |
| F6 | M3 解读和原文 | `tests/test_anchors.py`、`tests/e2e/interpret.spec.ts`。批量跳过红项与低置信度项，章条页定位、水印和人工更正可追溯 | P4 阶段 1 的 12 板块、风险来源与高亮 |
| F7 | M4 合规与报价 | `tests/test_risks.py`、`tests/test_pricing.py`、`tests/test_decisions.py`、`tests/e2e/matching.spec.ts`。逐行复算下表，整批导入失败不写入，四选一保留原风险，绿项零调用 | P4 阶段 2 五组左右对照、报价编辑与导入 |
| F8 | M5 大纲 | `tests/test_outline.py`、`tests/e2e/authoring.spec.ts`。重复映射不虚增覆盖，缺评分项、缺必答章或空标题均拦截 | P4 阶段 3 一级目录锁定、删章二次确认 |
| F9 | M5 正文、套表和快照 | `tests/test_sections.py`、`tests/test_tables.py`、`tests/e2e/authoring.spec.ts`。手改不被覆盖，回滚新增版本，四表与大写同源 | P4 阶段 4 分区、待补充跳转和版本切换 |
| F10 | M6 拼装与复验 | `tests/test_layout.py`、`tests/test_diff.py`、`tests/test_render.py`、`tests/e2e/layout.spec.ts`。段序、单元格和字数逐项比对，错一字即停，附件页序正确 | P4 阶段 5 A4 三区预览、差异定位和草稿水印 |
| F11 | M7 终审及导出 | `tests/test_review.py`、`tests/test_export.py`、`tests/e2e/review.spec.ts`。五检和三大雷区逐类触发，7/8 字边界、二次确认、并发改稿、未选格式、风险首页均覆盖 | P4 阶段 6 整改回跳、简报、红项阻断与风险首页 |
| F12 | M0–M7 插件与七项技能 | `tests/test_poc.py`、`tests/test_guard.py`、`tests/test_outbound.py`、`tests/e2e/poc.spec.ts`。逐阶段校验七项技能，拒绝越权与文件内指令，脱敏出站逐笔匹配台账 | P4 助手建议与任务，P5 只读连接状态 |
| F13 | M2、M4 参数与重算 | `tests/test_rules.py`、`tests/test_decisions.py`。1 与 730 有效，0 与 731 拒绝，保存有审计，重算影响知识库和在编项目 | P5 校验规则，P2 临期统计同步变化 |
| F14 | M0、M1、M4、M7 离线 | `tests/test_offline.py`、`tests/e2e/offline.spec.ts`。无密钥或手动离线均零模型请求，六阶段和 F7 全部可复跑 | P5 离线开关、P4 顶部提示 |
| F15 | M1–M7 任务及台账 | `tests/test_jobs.py`、`tests/test_audit.py`、`tests/test_outbound.py`。断线刷新、重启重试、取消后晚到结果、只追加和零正文逐项验证 | P5 后台任务、业务操作与外发记录筛选 |
| §5、§8 | M0、M7 资源和体验 | `tests/test_capacity.py`、`tests/test_performance.py`、`tests/e2e/visual.spec.ts`。核实运行配置、样本页数、重复次数、耗时与截图 | P0–P5 按下列矩阵对照 |

**F7 主样本逐项断言（M4 起每批离线复跑）**

| 输入 | 应观察到的结果 |
| --- | --- |
| 证书与星号条款 | `CERT-004` 到期日 2026-03-01 早于投标截止日 2026-05-06，红。`*1` 数据库未入目录且缺截图、`*3` 缺承诺书与兼容证明，各自红并定位原文 |
| 业绩 | 剔除 `PERF-004`（10 kV）与 `PERF-005`（2022 年）。`PERF-006` 缺供货范围页标黄且不计入。`PERF-001/002/003` 去重后 3 项，前两项基础 1 分，新增一项 0.5 分，合计 **1.5 分**，断言不等于 2.5 |
| 技术 | 750 W > 700 W 与 11 m/s < 12 m/s 两项负偏离标黄，外壳非铝合金扣 2 分 |
| 报价 | 七行合计 230 + 54 + 68 + 18 + 7 + 45 + 40 = **462 万**，不超 488 万。等于限价不判超限，超过立即红。零整比 52.44 / 46.0 = **1.14**，分母为零提示核对 |
| 基准价 | 假设 472 万时，报价 462 万偏差率约 −2.12%，得 **36.06 分**。覆盖等价 35 分、上下界 45/25 分和有效报价数 5、6、10、11 的截尾边界。缺漏项占比达到 15% 判否决 |

- **页面证据**。按原型截 P0 登录、P1 项目与归档、P2 双栏复核、P3 方案块、P4 选包与六表及阶段 1–6、P5 四页签。覆盖 1440×900 和 1280×800、系统/浅色/深色、侧栏 240/58 px、48 px 顶栏、助手收展。用脱敏样本产生的实际状态或测试夹具触发空、加载、出错、成功，核对三业务入口、七组文件、唯一主按钮、中文提示、风险图标与文字、无横向溢出。原型四态开关只用于验收对照。
- **性能证据**。先在本地按目标限额分别记录 1、2 人操作，常规交互 P95 ≤1.5 秒。主样本是重构文本，另用同源内容分页生成并核对实际 144 页的可检索 PDF，解析 ≤90 秒，首次进度 ≤10 秒。分别计时确定性合规重算、三大雷区扫描、0 字 Diff，每项 ≤2 秒。OCR 与格式转换另报耗时和内存，不混入纯文本解析。

### 2. 提 PR 前必跑清单
- 逐条自查 `team-coding-standards` 所有 **【强制】** 项（四层边界、单文件≤300行/单函数≤50行/嵌套≤3层、注释与脱敏日志、类型与定点数精度）。
- 运行 `make lint`（必须以 `LINT OK` 结束）并原样贴出最后几行输出。
- 运行 `make test`（必须以 `ALL CHECKS PASSED` 结束）并原样贴出最后几行输出。
- 运行 `make build` 验证构建通过。

依据 `team-coding-standards` 强制项。从 M0 起接通现有 CI 的 `make lint` 和 `make test`。由 `scripts/dev/` 在锁定依赖的环境内执行，无需改受保护工作流。工具缺失、检查失败或业务测试未运行均返回失败。S3 在每次提 PR 前逐条自查并附结果，S5 按条款复核，违规先修再合。

| 检查 | 必须满足 |
| --- | --- |
| Python | Ruff 格式检查、静态检查、导入排序和圈复杂度，mypy 严格类型检查。核心模块及公开接口完整标注类型 |
| TypeScript | Prettier 格式检查，ESLint 检查导入顺序、圈复杂度、嵌套和新增 `any`，TypeScript 开 `strict` 并运行 `tsc --noEmit` |
| 结构与体量 | `check_dependencies.py` 和前端导入规则拒绝跨层反向引用与环。`check_limits.py` 检查文件 ≤300 行（仅纯类型定义或生成文件例外）、函数 ≤50 行、条件嵌套 ≤3 层。两种语言的圈复杂度项目初值建议 ≤10，超限按职责拆分 |
| 业务与接口 | `test_boundaries.py` 覆盖禁止依赖，`test_contracts.py` 核对 OpenAPI、生成类型、错误结构与样例一致。金额、费率、税率、评分使用 Decimal 或最小整数单位，覆盖零值、等于上限、刚超限、临期前后及无效输入。核心规则不连数据库或网络即可单测 |
| 人工复核 | 按架构 §1 检查命名、注释、异常、脱敏及单一职责。禁止用忽略指令隐藏问题。确有必要须同行说明理由并经评审确认，项目例外在 `AGENTS.md` 说明。不得跳过、删改原测试使结果转绿 |

- **本次规划**。运行 `git diff --check`、`make lint`、`make test`、`make build` 以及 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch plan/bid-workbench-v1`。提交时计划标为待审批，合入后由仓库工作流为计划生成状态 PR，项目负责人合并后回写已批准。本批只验证文档、制品链与现有治理测试。
- **实施各批**。本地 `docker compose up -d`，运行 `make lint`、`make test`、`make build` 和 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch feat/bid-workbench-v1`。M0 起用 `scripts/dev/measure.sh` 保存脱敏测量结果，M7 用 `scripts/dev/demo.sh` 复演无密钥全流程。业务测试入口必须实际运行已落地的测试，失败不得跳过。PR 原样附验证输出，标注未通过项与偏离。
