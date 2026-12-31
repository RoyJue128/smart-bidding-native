# Plan: 智能标书工作台第一版
作者：S3-构建工程师（只读规划模式产出）｜审批：项目负责人｜状态：已批准｜日期：2026-12-30

<!-- 标准：一个没看过这段对话的工程师，光凭这份计划和 architecture.md 就能按顺序完成实现、排期核对与验收。 -->

## 里程碑与排期总表

**当前交付范围**　M1–M7 已随 [PR #13](https://github.com/RoyJue128/smart-bidding-native/pull/13) 合入，[正式本机试用版](#正式本机试用版)已随 [PR #14](https://github.com/RoyJue128/smart-bidding-native/pull/14) 合入，[选包拆解与待核流程](#选包拆解与待核流程)已随 [PR #15](https://github.com/RoyJue128/smart-bidding-native/pull/15) 合入。本轮从 `fe93038` 继续[长章节拆解与逐批回退](#长章节拆解与逐批回退)。保留原审批、排期和里程碑记录，原估时不作为本轮剩余工时。

**从开工到完整版本可在本地试用，预计净历时 45.6–97.8 小时。** 这是同一个构建团队的初估，包含本地构建、联调、自测、修复复测和试用环境部署。还没有执行数据。实际交付时间须加上阻塞下一步的外部等待。

| 核算项 | 小时 | 如何理解 |
| --- | --- | --- |
| 构建团队累计投入 | 67–134 | 主对话与执行对话主动工作的时间相加，含并行部分 |
| 并行后的主动工作历时 | 36.7–73.4 | 每批先定接口，取并行任务中耗时最长的一条，再顺序集成和复测 |
| 本地机器阻塞时间 | 8.9–24.4 | 等构建、测试与本地冷启动，只计无法并行消化的部分 |
| 到本地试用的净历时 | **45.6–97.8** | 主动工作历时加机器阻塞时间，累计投入不再相加 |

[规格 §7.3](../specs/bid-workbench-v1.spec.md#73-阶段三-plan-首步-poc-门禁与部署路径)另有 **1–2 天**首步验证窗口。若按连续自然时间预留整个窗口，用 24–48 小时替换 M0 的 6.3–13.6 小时，预计 **63.3–132.2 小时**，再加外部等待。验证窗口按需使用，不能到期自动放行。

**交付边界。** 两份修订稿经负责人确认、合入并明确启动开发后开始计时。各批在本地联调并交接，完整版本在负责人本机启动且复测通过后，提供地址、脱敏样本和一页清单。负责人从上传一份招标文件、核对拆解和原文开始集中试用。明确通过该版本后才安排阿里云预发，生产另行授权。

**外部等待单列。** M0 已单独合入。M1 起各里程碑按退出条件在本地衔接，完整版统一交接独立验收、代码评审和负责人合并。交付前还须拿到同版本独立全量验收与评审结果。这些环节由构建团队向外移交，不占开发对话，耗时未承诺。按提交验收至可以继续的实际阻塞时段计，重叠区间只算一次，扣除已计入的修复和复测。等待机器规格、外部服务恢复、资源批准及本地试用环境可用也按实顺延。负责人试用、反馈修订与云端发布另排。

| 里程碑 | 核心交付目标 | 覆盖需求（F 编号） | 前置依赖 | 预估工期 | 验收与退出标准 | 可独立合并 |
| --- | --- | --- | --- | --- | --- | --- |
| M0 | 技术前提 PoC、工程骨架与 CI 门禁 | F1、F5、F12、F14、F15 的前提 | 两份规划获批合入且负责人明确启动 | 6.3–13.6 小时 | P1 两轮、P2 和质量检查通过。P3 按负责人授权延期补测 | 是 |
| M1 | 登录、项目、任务、设置与助手外框 | F1、F2、F5、F12、F14、F15 | M0 | 4.8–10.2 小时 | 两组织互不可见，三种入口同判，重试仅一份结果 | 否 |
| M2 | 企业资料、历史库与本机 OCR | F2、F4、F13、F15 | M1 | 4.7–10 小时 | 五类资料与两种历史来源可区分，未复核、未清洗或失效项零召回 | 否 |
| M3 | 拆解、选包、补遗和阶段 1 | F2、F3、F5、F6、F12、F15 | M2 文件处理 | 5.2–11 小时 | 六表可追溯，错包为零，补遗增量可复核，批量误确认为零 | 否 |
| M4 | 阶段 2 匹配、裁决和报价 | F5、F7、F12、F13、F14 | M2 资料、M3 条款 | 5.6–11.8 小时 | F7 全部断言通过，红项无静默放行，导入错误零写入 | 否 |
| M5 | 阶段 3–4 大纲、正文与版本 | F5、F8、F9、F12 | M4 确认 | 5–10.8 小时 | 评分项覆盖 100%，必答齐全，空标题 0，四表同源，回滚留痕 | 否 |
| M6 | 阶段 5 整本排版与草稿 | F5、F9、F10 | M5 正文基线 | 5.2–11.2 小时 | 正文增删 0 字，附件齐序，篡改一字必拦截 | 否 |
| M7 | 阶段 6 终审、导出、归档与本地交付 | F2、F5、F10–F15，回归 F1–F15 | M6 成品证明 | 8.8–19.2 小时 | 五检与双格式通过，完成本地全量回归，交付可复现试用版 | 否 |

**交付方式变更（2026-12-30）。** M0 已通过 [PR #12](https://github.com/RoyJue128/smart-bidding-native/pull/12) 合入。按负责人决定，M1–M7 在 `feat/bid-workbench-v1` 上顺序集成，以一个完整版 PR 交付。各里程碑的范围和验收条件不变。支线做局部验证，联调自测汇合后在同一副本集中执行 `make lint && make test && make build` 和真实本地联调，未完成的功能不开放。除本次明确延期的 P3 外，M0 任一关键项失败或未验证，按[架构 §8](bid-workbench-v1.architecture.md#8-首步-poc-验证清单与回退门禁)暂停并处理。

**一个需求主对话，按需复用执行对话**

主对话统筹接口、依赖、任务分配和交付，M1 起由联调自测负责集成验证。前端、后端、数据处理、AI 功能和联调自测是同一构建团队内的执行对话。只在获准开工且有任务时使用。每批固定一个主对话，另用 3–5 个执行对话。最多涉及 **6 个对话，同时执行最多 5 路**。主对话在并行开发期间等待交付，不占第六路。独立验收、评审和发布不在此列。

| 批次 | 主对话 + 执行对话 | 峰值并发 | 先满足什么 | 可以同时做什么 | 何时汇合 |
| --- | --- | --- | --- | --- | --- |
| M0 | 1 + 3 | 3 | 固定候选、隔离环境和样例 | 前端准备插件，后端准备接口，联调自测准备探针 | 插件可加载后依次验构建与预览、裁剪与离线、同机容量，独占试验环境 |
| M1 | 1 + 4 | 4 | M0 通过，身份和任务契约确定 | 前端外框、后端会话与阶段、数据隔离、联调用例 | 双组织迁移完成，联通登录、项目和断线续接 |
| M2 | 1 + 4 | 4 | 上传、资料和历史来源约定完成 | 前端双栏、后端版本与清洗、数据解析与索引、联调样例 | 原件可定位后，测低置信复核和旧版撤索引 |
| M3 | 1 + 5 | 5 | M2 提供文档解析，锁定锚点与条款结构 | 前端选包、后端规则、数据切章、AI 抽取、联调样例 | 候选带来源后核对六表、原文更正与补遗 |
| M4 | 1 + 5 | 5 | 已确认条款与可检索资料就绪 | 前端报价、后端核算、数据导入、AI 缺口建议、联调用例 | 导入与报价版本一致后跑 F7 全量及改价联动 |
| M5 | 1 + 5 | 5 | 目录、报价和材料引用已定 | 前端编辑、后端覆盖与表格、数据快照、AI 草稿、联调用例 | 以同一章节版本核对手改保护、套表和回滚 |
| M6 | 1 + 4 | 4 | 正文与附件基线冻结 | 前端预览、后端复验规则、数据转换、联调差异样例 | 真实转换器就绪后逐段校对成品与附件 |
| M7 | 1 + 5 | 5 | M6 证明有效，放行与快照接口冻结 | 前端终审、后端放行、数据归档、AI 简报、全量回归准备 | 先联调阻断与双格式导出，再部署本地候选版、全量回归并交接 |

并行前须具备同一提交基线、冻结的接口样例、互斥的写入清单、可分离的测试库和临时目录。页面用样例开发，服务按接口读取替身，联调自测只提前准备测试，不提前判定通过。接口未定、文件冲突、同机资源不足或并发额度不够时，主对话把受影响任务顺排，按实际执行顺序重算，不压缩质量检查。

<details>
<summary>展开 114 项任务、修改轮次和各批小时估算</summary>

**任务和计数方法**

每个顿号分隔一项可验收的工作，含直接相关的局部测试。标 ② 的任务涉及跨模块、权限、精度或文档处理，按两轮修改估算，其余各一轮。主对话先交接口、样例和公共准备文件。其余各列在同一批内并行，各对话内部逐项完成。联调自测列先列提前编写的用例，运行、分析与复测另计。空缺用「无」表示，该批不启用此对话。

| 批次 | 主对话先交付 | 前端 | 后端 | 数据处理 | AI 功能 | 联调自测准备 |
| --- | --- | --- | --- | --- | --- | --- |
| M0 | 锁版与本地骨架②、预览契约及门禁② | 最小插件打包②、锚点与水印预览②、工具裁剪② | 预览接口、文档适配②、隔离与离线校验② | 无 | 无 | 守卫与预览用例②、容量测量脚本② |
| M1 | 会话项目契约、任务与助手契约 | 登录和侧栏、项目与切换、设置与助手② | 认证和会话②、项目状态机②、任务续接②、审计与离线设置 | 组织和项目迁移②、私桶与行策略②、任务及审计仓储 | 无 | 登录与项目回归、隔离和重试用例② |
| M2 | 资产与历史契约 | 资料树与上传、双栏复核②、历史筛选和预览 | 上传和版本②、证书与合同、历史清洗②、召回编排 | 资料和规则迁移、解析与 OCR②、资产与历史仓储、向量索引② | 无 | 上传与复核回归、失效召回用例 |
| M3 | 拆解与复核契约② | 上传选包、六表与解读②、原文与差异② | 选包与硬扫②、条款合并②、补遗版本②、人工确认 | 文档表与仓储、切章与坐标②、第六章范本② | 受控模型出口②、分章抽取技能②、离线候选 | 选包和锚点回归②、补遗与外发核对 |
| M4 | 匹配与报价契约② | 五组对照、报价编辑与导入②、裁决和重算 | 资格与业绩②、评分和偏离②、金额与基准价②、裁决留痕、规则重算② | 匹配及报价迁移、导入解析②、定价仓储 | 缺口补救技能、偏离建议技能 | 样本陷阱全量断言②、导入与裁决回归② |
| M5 | 大纲与版本契约 | 大纲编辑、草稿与正文隔离②、占位和回滚 | 目录与覆盖②、确定性表格②、人工插入与绑定、版本冲突与恢复② | 章节和版本迁移、快照仓储② | 大纲规划、逐章建议②、一致性与占位扫描 | 目录与正文回归、表格与回滚校验② |
| M6 | 排版与证明契约 | 版式与预览②、差异定位和草稿 | 冻结顺序、装配与附件②、逐字复验②、版式确认 | 排版配置存取、套打与拼装②、转换与文本抽取② | 无 | 版式与水印回归、段落和附件差异样例② |
| M7 | 终审与归档契约、试用环境与交付脚本② | 终审与回跳、格式与导出、归档与风险提示 | 五检与三大雷区②、豁免与放行②、双格式导出②、归档与重试 | 决策与快照迁移、导出清单与仓储②、风险首页与成品复验② | 终审简报技能、离线全流程适配② | 终审和导出回归②、离线与视觉矩阵②、性能与恢复脚本② |

**AI 主动投入（小时）**

主对话每批阅读上下文、核对依赖和分配文件估 0.3–0.6 小时。每个参与的执行对话读接口和相关实现估 0.2–0.4 小时，每批只计一次。每项生成初稿及配套改动估 0.2–0.4 小时，每轮定位和修改估 0.1–0.2 小时。共 114 项、178 轮局部修改。联调后另预留 21 轮修复，按同一单轮区间计入汇合后工作。轮次只作预算，未达标必须继续修复和复测。

| 批次 | 项数 / 局部修改轮 / 联调修复轮 | 阅读与分配 | 首次生成 | 局部修改 | 联调后修复 |
| --- | --- | --- | --- | --- | --- |
| M0 | 10 / 19 / 2 | 0.9–1.8 | 2–4 | 1.9–3.8 | 0.2–0.4 |
| M1 | 14 / 21 / 2 | 1.1–2.2 | 2.8–5.6 | 2.1–4.2 | 0.2–0.4 |
| M2 | 14 / 19 / 2 | 1.1–2.2 | 2.8–5.6 | 1.9–3.8 | 0.2–0.4 |
| M3 | 16 / 27 / 3 | 1.3–2.6 | 3.2–6.4 | 2.7–5.4 | 0.3–0.6 |
| M4 | 16 / 25 / 3 | 1.3–2.6 | 3.2–6.4 | 2.5–5 | 0.3–0.6 |
| M5 | 15 / 22 / 2 | 1.3–2.6 | 3–6 | 2.2–4.4 | 0.2–0.4 |
| M6 | 12 / 18 / 3 | 1.1–2.2 | 2.4–4.8 | 1.8–3.6 | 0.3–0.6 |
| M7 | 17 / 27 / 4 | 1.3–2.6 | 3.4–6.8 | 2.7–5.4 | 0.4–0.8 |
| 合计 | 114 / 178 / 21 | 9.4–18.8 | 22.8–45.6 | 17.8–35.6 | 2.1–4.2 |

**汇合、验证和本地交付（小时）**

主对话集成接口、数据与页面，每组正常和失败路径估 0.2–0.4 小时，按批次 2–4 组，资料与章节另核对一次版本。联调自测对话接管真实环境，组织用例、核对结果、复现缺陷与修后重测，按每组证据 0.1–0.2 小时估算。主对话每批另留 0.3–0.6 小时启动检查、核对差异和整理 PR。M7 额外留 0.5–1 小时准备干净试用库、样本、启动配置和操作清单。下表仅含主动时间。

| 批次 | 真实联调 | 内部自测 | 联调后修复 | 修后复测 | 整理交付 | 本地部署 | 汇合后合计 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M0 | 0.6–1.2 | 0.5–1 | 0.2–0.4 | 0.2–0.4 | 0.3–0.6 | 0 | 1.8–3.6 |
| M1 | 0.4–0.8 | 0.4–0.8 | 0.2–0.4 | 0.2–0.4 | 0.3–0.6 | 0 | 1.5–3 |
| M2 | 0.5–1 | 0.5–1 | 0.2–0.4 | 0.3–0.6 | 0.3–0.6 | 0 | 1.8–3.6 |
| M3 | 0.6–1.2 | 0.6–1.2 | 0.3–0.6 | 0.3–0.6 | 0.3–0.6 | 0 | 2.1–4.2 |
| M4 | 0.6–1.2 | 0.6–1.2 | 0.3–0.6 | 0.3–0.6 | 0.3–0.6 | 0 | 2.1–4.2 |
| M5 | 0.5–1 | 0.5–1 | 0.2–0.4 | 0.3–0.6 | 0.3–0.6 | 0 | 1.8–3.6 |
| M6 | 0.6–1.2 | 0.6–1.2 | 0.3–0.6 | 0.3–0.6 | 0.3–0.6 | 0 | 2.1–4.2 |
| M7 | 0.8–1.6 | 1.2–2.4 | 0.4–0.8 | 0.6–1.2 | 0.3–0.6 | 0.5–1 | 3.8–7.6 |
| 合计 | 4.6–9.2 | 4.9–9.8 | 2.1–4.2 | 2.5–5 | 2.4–4.8 | 0.5–1 | 17–34 |

**阻塞下一步的机器时间（小时）**

M0 含两次干净构建、离线与限额试验。M1–M4 含增量构建、单元、接口、浏览器检查与修后重跑。M5–M6 增加文档渲染和逐字复验。M7 含完整构建、冷启动和全量回归。与其他任务重叠的本地运行时间不在此重复相加。

| 批次 | 等构建 | 等检查、测试与复测 | 等本地启动 | 机器合计 |
| --- | --- | --- | --- | --- |
| M0 | 0.8–2 | 1.2–3 | 0 | 2–5 |
| M1 | 0.3–0.8 | 0.4–1.2 | 0 | 0.7–2 |
| M2 | 0.3–0.8 | 0.4–1.2 | 0 | 0.7–2 |
| M3 | 0.3–0.8 | 0.4–1.2 | 0 | 0.7–2 |
| M4 | 0.3–0.8 | 0.4–1.2 | 0 | 0.7–2 |
| M5 | 0.3–0.8 | 0.6–1.8 | 0 | 0.9–2.6 |
| M6 | 0.3–0.8 | 0.6–1.8 | 0 | 0.9–2.6 |
| M7 | 0.5–1.2 | 1.5–4 | 0.3–1 | 2.3–6.2 |
| 合计 | 3.1–8 | 5.5–15.4 | 0.3–1 | 8.9–24.4 |

**关键路径复算（小时）**

各列包含各自的阅读、生成和局部修改。每批主动投入是主对话前置、各执行对话和汇合后主动时间之和。每批净历时只取主对话前置、最长并行任务、汇合后主动时间和机器等待。联调后修复在上面两张表中是同一项，汇总时只算一次。M0–M7 顺序相加，没有跨批重叠。

| 批次 | 主对话前置 | 前端 | 后端 | 数据处理 | AI 功能 | 联调准备 | 最长并行任务 | 主动投入 | 净历时 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0 | 1.1–2.2 | 1.4–2.8 | 1.3–2.6 | 0 | 0 | 1–2 | 1.4–2.8 | 6.6–13.2 | 6.3–13.6 |
| M1 | 0.9–1.8 | 1.2–2.4 | 1.7–3.4 | 1.3–2.6 | 0 | 0.9–1.8 | 1.7–3.4 | 7.5–15 | 4.8–10.2 |
| M2 | 0.6–1.2 | 1.2–2.4 | 1.6–3.2 | 1.6–3.2 | 0 | 0.8–1.6 | 1.6–3.2 | 7.6–15.2 | 4.7–10 |
| M3 | 0.7–1.4 | 1.3–2.6 | 1.7–3.4 | 1.3–2.6 | 1.3–2.6 | 0.9–1.8 | 1.7–3.4 | 9.3–18.6 | 5.2–11 |
| M4 | 0.7–1.4 | 1.2–2.4 | 2.1–4.2 | 1.2–2.4 | 0.8–1.6 | 1–2 | 2.1–4.2 | 9.1–18.2 | 5.6–11.8 |
| M5 | 0.6–1.2 | 1.2–2.4 | 1.7–3.4 | 0.9–1.8 | 1.2–2.4 | 0.9–1.8 | 1.7–3.4 | 8.3–16.6 | 5–10.8 |
| M6 | 0.6–1.2 | 0.9–1.8 | 1.6–3.2 | 1.3–2.6 | 0 | 0.9–1.8 | 1.6–3.2 | 7.4–14.8 | 5.2–11.2 |
| M7 | 1–2 | 1.1–2.2 | 1.7–3.4 | 1.3–2.6 | 0.9–1.8 | 1.4–2.8 | 1.7–3.4 | 11.2–22.4 | 8.8–19.2 |
| 合计 | 6.2–12.4 | 9.5–19 | 13.4–26.8 | 8.9–17.8 | 4.2–8.4 | 7.8–15.6 | 13.5–27 | 67–134 | 45.6–97.8 |

例如 M4 下界，主对话先用 0.7 小时确定匹配与报价契约。前端、后端、数据处理、AI 功能、联调准备分别用 1.2、2.1、1.2、0.8、1 小时。并行段由后端的 2.1 小时决定。加上 2.1 小时汇合后工作与 0.7 小时机器等待，本批净历时 5.6 小时，累计投入 9.1 小时。

**校准。** 以上是任务级初估。启动后记录每批每个对话的起止时间、任务量、生成与修改轮次、构建缓存、失败复测、机器阻塞和外部等待。M0 用实际构建与试验耗时替换估算，M1 首次完整联调后分别核对普通与两轮任务的耗时分布、实际并发和返工率。按剩余任务重算最长路径，样本不足保留区间，新增阻塞单列并顺延。

</details>

---

## 会变动的文件

原规划 PR 仅新增本文件 `plans/bid-workbench-v1.plan.md` 和 [技术架构](bid-workbench-v1.architecture.md)（`plans/bid-workbench-v1.architecture.md`）。基线为 [意图](../intent/bid-workbench-v1.md)、[获批规格](../specs/bid-workbench-v1.spec.md) 与 [交互原型](../specs/prototypes/bid-workbench-v1/index.html)。一期权限按规格 §10 的第 7、10 项执行，同组织内部成员共用，跨组织始终隔离。

<details>
<summary>展开按四层和批次分组的实施文件清单</summary>

下列均为实现阶段相对仓库根目录的拟用路径，按首次引入批次列出，后续同职责修改复用原文件。`AGENTS.md` 更新命令和架构摘要，`.env.example` 只列变量名。技能按编排用例挂载，独立存放。目录与准入规则见[四层职责](bid-workbench-v1.architecture.md#1-系统总览与目录分层)。

- **工程与门禁配置**：
  - M0 `apps/api/main.py`、`AGENTS.md`、`compose.yaml`、`.env.example`、`scripts/dev/test-app.sh`、`scripts/dev/lint-app.sh`、`scripts/dev/build-app.sh`、`scripts/dev/measure.sh`、`scripts/dev/check_dependencies.py`、`scripts/dev/check_limits.py`、`apps/web/Dockerfile`、`apps/web/package.json`、`apps/web/pnpm-lock.yaml`、`apps/web/pnpm-workspace.yaml`、`apps/web/tsconfig.json`、`apps/web/eslint.config.mjs`、`apps/web/prettier.config.mjs`、`apps/web/harness.lock`、`apps/web/cordis.patch.yml`、`apps/api/Dockerfile`、`apps/api/pyproject.toml`、`apps/api/uv.lock`、`apps/contracts/openapi.json`、`apps/web/playwright.config.ts`
  - M0 本地隔离容量实验专用 `scripts/dev/m0/Dockerfile`、`scripts/dev/m0/runtime.py`（离线装配与前置核验）、`scripts/dev/m0/gateway.py`（受保护的同源预览）、`scripts/dev/m0/browser.mjs`（macOS 沙箱浏览器驱动与交互计时）、`scripts/dev/m0/client_metrics.py`（仅采集本轮浏览器与 Node 驱动开销）、`scripts/dev/m0/host_client.py`（校准跨进程时钟、汇总客户端指标）、`scripts/dev/m0/ocr.py`、`scripts/dev/m0/documents.py`（同样本候选对照及串行扫描、转换、恢复）、`scripts/dev/m0/run.py`（驱动本机客户端，对齐任务时序并汇总服务与客户端采样）、`scripts/dev/m0/sampling.py`（按项目批量采集，分别报告同窗用量、生命周期峰值和后台负载）。限 P1、P2 通过后的本机独占试验，不提前实现 M1、M2 业务。
  - M1 `scripts/dev/init_account.py`、`scripts/dev/local_stack.py`（本机临时账号及隔离栈）、`apps/contracts/workbench.json`（独立业务契约）
  - M2 `scripts/dev/prepare_documents.py`（本机离线镜像准备）、`scripts/dev/check_documents.py`（同页 OCR 对照和文档适配检查）
  - M3 `scripts/dev/build-app.sh`（显式收录和校验本阶段技能说明）、`scripts/dev/test-app.sh`（保留原套件，追加招标解读单测和独立实栈入口）、`AGENTS.md`（本机复现条件）
  - M7 `scripts/dev/demo.sh`、`scripts/dev/local_acceptance.md`

- **数据库与迁移（`db/`）**：
  - M1 `db/schema/01_identity.sql`、`db/schema/02_projects.sql`、`db/schema/03_jobs_audit.sql`、`db/schema/04_storage.sql`、`db/migrations/001_core.sql`
  - M2 `db/schema/05_library.sql`、`db/schema/06_rules.sql`、`db/migrations/002_library.sql`
  - M3 `db/schema/07_tenders.sql`、`db/migrations/003_tenders.sql`，沿用临时栈的顺序迁移。`scripts/dev/prepare_tenders.py` 离线准备解析镜像，`apps/api/{pyproject.toml,uv.lock}` 锁定依赖。
  - M4 `db/schema/08_matching.sql`、`db/migrations/004_matching.sql`
  - M5 `db/schema/09_sections.sql`、`db/migrations/005_sections.sql`
  - M6 `db/schema/10_layout.sql`、`db/migrations/006_layout.sql` 保存排版、绑定和有效版视图。
  - M7 `db/schema/11_review.sql`、`db/migrations/007_review.sql`

- **后端 · 接入层（`routers`）**：
  - M0 `apps/api/routers/health.py`、`apps/api/routers/preview.py`、`apps/api/routers/schemas.py`
  - M1 `apps/api/routers/context.py`、`apps/api/routers/contract.py`（工作台响应契约）、`apps/api/routers/schemas.py`（仅统一阶段未开放提示）、`apps/api/routers/shell.py`、`apps/api/routers/sessions.py`、`apps/api/routers/projects.py`、`apps/api/routers/jobs.py`、`apps/api/routers/settings.py`、`apps/api/routers/errors.py`。助手请求归项目路由，任务操作归任务路由
  - M2 `apps/api/routers/assets.py`、`apps/api/routers/history.py`
  - M3 `apps/api/routers/{tenders,addenda,tender_contract}.py` 实现原件、选包、复核、补遗及样例。复用 `apps/api/main.py`、`apps/api/routers/{context,contract,errors,jobs,projects,shell}.py` 和 `apps/contracts/workbench.json` 接入业务契约、任务与直达路由。
  - M4 `apps/api/routers/{matches,prices,match_contract}.py`，复用 `apps/api/main.py`、`apps/api/routers/{context,contract,errors,jobs,shell,tenders}.py` 和 `apps/contracts/workbench.json`
  - M5 `apps/api/routers/{outlines,sections,author_contract}.py` 提供大纲与章节契约，复用 `apps/api/routers/{context,contract,errors,jobs,shell,tenders}.py`、`apps/api/main.py` 和 `apps/contracts/workbench.json`。
  - M6 `apps/api/routers/{layouts,layout_contract}.py` 提供任务、实页与草稿契约。复用 `apps/api/main.py`、`apps/api/routers/{context,contract,errors,jobs,shell,tenders}.py` 和 `apps/contracts/workbench.json`，保持 M0 契约。
  - M7 `apps/api/routers/reviews.py`、`apps/api/routers/exports.py`

- **后端 · 编排层（`services`）**：
  - M0 `apps/api/services/preview.py`
  - M1 `apps/api/services/access.py`、`apps/api/services/projects.py`、`apps/api/services/jobs.py`、`apps/api/services/audit.py`、`apps/api/services/settings.py`、`apps/api/services/sessions.py`。阶段授权由项目编排调用领域规则，M1 不执行模型外发
  - M2 `apps/api/services/catalog.py`（事务与工具装配）、`apps/api/services/library_lease.py`（资料任务续租）、`apps/api/services/library_tasks.py`（领取和发布）、`apps/api/services/library_views.py`（授权列表与水印预览）、`apps/api/services/rules.py`（规则版本）、`apps/api/services/uploads.py`、`apps/api/services/library.py`、`apps/api/services/history.py`、`apps/api/services/retrieval.py`
  - M3 `apps/api/services/{tenders,addenda,skills,tender_state,tender_tasks,tender_views}.py`、`bidding-skills/tender-clause-extract/SKILL.md`。复用 `apps/api/services/{jobs,projects}.py` 接入任务、选包与阶段校验。
  - M4 `apps/api/services/{matching,decisions,imports,match_state,match_tasks,match_types,match_views}.py`（核算、裁决、任务、版本与展示），复用 `apps/api/services/{access,jobs,projects,rules}.py`、`bidding-skills/gap-remediation-advisor/SKILL.md`、`bidding-skills/deviation-table-draft/SKILL.md`
  - M5 `apps/api/services/{outline,sections,author_state,author_tasks,author_views}.py` 处理确认、任务及证据时效，复用 `apps/api/services/{jobs,projects}.py`。`apps/api/services/{addenda,imports,matching,tender_state,tender_tasks,tenders}.py` 在正式写入时区分有效变更与普通重开。打包 `bidding-skills/outline-planner/SKILL.md`、`bidding-skills/section-draft-writer/SKILL.md`、`bidding-skills/consistency-and-placeholder-scan/SKILL.md`
  - M6 `apps/api/services/{layout,layout_files,layout_tasks,layout_views}.py` 负责冻结输入、私桶、续做、回执和预览。复用 `apps/api/services/{audit,jobs,projects,sections}.py`，确认请求重放先读回执。
  - M7 `apps/api/services/review.py`、`apps/api/services/export.py`、`bidding-skills/supervisor-review-brief/SKILL.md`

- **后端 · 核心领域层（`domain`）**：
  - M0 `apps/api/domain/anchors.py`、`apps/api/domain/ports.py`
  - M1 `apps/api/domain/records.py`、`apps/api/domain/operations.py`（任务归属与私桶访问协议）、`apps/api/domain/workflow.py`、`apps/api/domain/errors.py`
  - M2 `apps/api/domain/library.py`（两库数据及本机文档、向量与仓储端口）、`apps/api/domain/certificates.py`、`apps/api/domain/contracts.py`、`apps/api/domain/clean_blocks.py`
  - M3 `apps/api/domain/{tenders,tender_input,clauses,changes,redaction,errors}.py` 定义解析端口、作用域、置信度、变更、脱敏与业务错误。
  - M4 `apps/api/domain/matches.py`（报价、匹配快照与适配端口）、`apps/api/domain/eligibility.py`、`apps/api/domain/scoring.py`、`apps/api/domain/pricing.py`、`apps/api/domain/decisions.py`，复用 `apps/api/domain/{clauses,errors}.py`
  - M5 `apps/api/domain/{authoring,coverage,planning,tables,versions,writing}.py` 定义协议、评分覆盖、表格、版本与草稿约束，复用 `apps/api/domain/{errors,workflow,pricing}.py` 处理错误、阶段传播和报价等价判断。
  - M6 `apps/api/domain/{assembly,layouts,verify_text,errors}.py` 定义装配和复验协议、差异位置、版式建议与阶段门禁。
  - M7 `apps/api/domain/consistency.py`、`apps/api/domain/review.py`、`apps/api/domain/waivers.py`

- **后端 · 数据与适配层（`repositories` / `clients`）**：
  - M0 `apps/api/clients/documents/preview.py`、`apps/api/clients/documents/Dockerfile`
  - M1 `apps/api/repositories/core.py`、`apps/api/repositories/database.py`、`apps/api/clients/auth.py`、`apps/api/clients/storage.py`（内部读取同组织私桶对象）、`apps/api/repositories/projects.py`、`apps/api/repositories/jobs.py`、`apps/api/repositories/audit.py`。阶段状态归项目仓储，离线偏好和两类记录归审计仓储
  - M2 `apps/api/clients/documents/parse.py`、`apps/api/clients/documents/ocr.py`、`apps/api/clients/documents/{fields,render,worker}.py`（候选字段、分页水印和无网解析）、`apps/api/repositories/rules.py`、`apps/api/repositories/library.py`、`apps/api/repositories/history.py`、`apps/api/repositories/vectors.py`、`apps/api/clients/embeddings.py`
  - M3 `apps/api/clients/documents/{split,templates,tender_layout,word_nodes,ocr,worker}.py` 核对排版、章节和位置，`apps/api/clients/{deepseek,offline,tender_cues}.py` 提供受控协议和本机线索。`apps/api/repositories/{tenders,tender_files,tender_rows,database,jobs,projects}.py` 记录版本成员、原件、回执与租约。
  - M4 `apps/api/clients/offline.py`、`apps/api/clients/matching_advice.py`（按技能和缺失字段代号提供本机建议）、`apps/api/clients/documents/{import_sheet,binary_sheet,xml_sheet}.py`（本机按值读表）、`apps/api/repositories/{matches,pricing,match_evidence}.py`（匹配、报价和证据快照），复用 `apps/api/repositories/{database,jobs,vectors}.py` 和 `apps/api/{pyproject.toml,uv.lock}`
  - M5 `apps/api/repositories/{sections,section_rows,section_changes,section_evidence}.py`（版本、快照、发布与证据复验），复用 `apps/api/repositories/{database,jobs,matches,vectors}.py`。`apps/api/clients/{authoring,offline}.py` 提供本机技能。
  - M6 `apps/api/clients/documents/{assemble,layout_office,layout_word,layout_pdf,layout_read}.py` 将原定转换实现按预排、拼装与实物复读拆分。`apps/api/repositories/{layouts,database,jobs,projects}.py` 核对文件与版次。`apps/api/{pyproject.toml,uv.lock}` 锁定 DOCX 和 XML 依赖。
  - M7 `apps/api/repositories/decisions.py`、`apps/api/repositories/exports.py`、`apps/api/repositories/reviews.py`

- **前端（`apps/...`）**：
  - M0 `apps/web/src/index.ts`、`apps/web/src/ui/preview.ts`、`apps/web/src/application/openPreview.ts`、`apps/web/src/domain/anchor.ts`、`apps/web/src/adapters/client.ts`、`apps/web/src/adapters/guard.ts`、`apps/web/src/adapters/apiTypes.ts`、`apps/web/src/domain/ports.ts`、`apps/web/src/adapters/schemas.ts`
  - M1 `apps/web/src/ui/shell.ts`、`apps/web/src/ui/theme.css`、`apps/web/src/ui/projects.ts`、`apps/web/src/ui/workspace.ts`、`apps/web/src/ui/settings.ts`、`apps/web/src/ui/assistant.ts`、`apps/web/src/application/session.ts`、`apps/web/src/application/projects.ts`、`apps/web/src/application/jobs.ts`、`apps/web/src/domain/viewState.ts`、`apps/web/src/adapters/http.ts`、`apps/web/src/adapters/jobs.ts`、`apps/web/src/ui/login.ts`、`apps/web/src/ui/controls.ts`、`apps/web/src/ui/theme.ts`。构建入口增加 `login.js` 和 `theme.css`，预览及守卫沿用 M0 入口
  - M2 `apps/web/src/ui/upload.ts`、`apps/web/src/ui/library.ts`、`apps/web/src/ui/history.ts`、`apps/web/src/ui/ocr.ts`、`apps/web/src/application/library.ts`、`apps/web/src/application/history.ts`、`apps/web/src/adapters/uploads.ts`、`apps/web/src/adapters/catalogSchemas.ts`（业务响应校验）、`apps/web/src/domain/{catalog,history,library,rules}.ts`（两库规则与状态）、`apps/web/src/ui/{catalog,libraryJobs,retrieval,rules}.ts`、`apps/web/src/ui/catalog.css`（共用控件、任务、检索、规则与样式）
  - M3 `apps/web/src/` 内 `ui/{decompose,interpret,addenda,clausePreview,tables,tenderForm,flow}.ts` 与 `ui/interpret.css` 展示进度、选包和原件。`application/{interpret,tenderFiles}.ts`、`domain/{interpret,tenders}.ts`、`adapters/{preview,tenderSchemas}.ts` 提供调用和状态校验。复用 `index.ts`、`ui/{assistant,projects,shell,workspace}.ts`、`ui/theme.css`、`application/library.ts`、`adapters/{http,uploads}.ts`。
  - M4 `apps/web/src/ui/{matching,matchDetail,matchFlow,decisions,materials,pricing,priceFields,priceTrials}.ts`、`apps/web/src/ui/matching.css`、`apps/web/src/application/{matching,imports}.ts`、`apps/web/src/domain/{matching,matchSources,priceInput}.ts`、`apps/web/src/adapters/{matching,matchSchemas}.ts`。复用 `apps/web/src/index.ts`、`apps/web/src/adapters/{http,uploads}.ts`、`apps/web/src/ui/{assistant,decompose,rules,shell,workspace}.ts` 和 `apps/web/src/ui/theme.css`
  - M5 `apps/web/src/ui/{authoring,outline,outlineMapping,sections,drafts,versions,writingFlow,writingSource}.ts`、`apps/web/src/ui/writing.css` 提供大纲与正文编辑、来源、冲突和版本确认。复用 `apps/web/src/index.ts`、`apps/web/src/ui/{assistant,decompose,matchDetail,shell,workspace}.ts` 和 `apps/web/src/ui/theme.css`。
  - M5 `apps/web/src/application/{outline,sections}.ts`、`apps/web/src/domain/{editorState,writing}.ts`、`apps/web/src/adapters/{http,writing,writingSchemas}.ts` 处理两阶段读写、人工编辑和任务回执。
  - M6 `apps/web/src/ui/{layout,layoutFlow,layoutForm,layoutPreview,layoutProof}.ts` 及 `apps/web/src/ui/{layout,theme}.css` 展示参数、实页、差异与阻断。`apps/web/src/application/layout.ts`、`apps/web/src/domain/layout.ts`、`apps/web/src/adapters/{http,layoutSchemas,render}.ts` 核对回执。复用 `apps/web/src/index.ts` 和 `apps/web/src/ui/{assistant,decompose,shell,workspace}.ts`。
  - M7 `apps/web/src/ui/review.ts`、`apps/web/src/ui/exports.ts`、`apps/web/src/application/review.ts`、`apps/web/src/application/exports.ts`

- **测试（`tests/`）**：
  - M0 `tests/conftest.py`、`tests/test_poc.py`、`tests/test_guard.py`、`tests/test_contracts.py`、`tests/test_boundaries.py`、`tests/e2e/poc.spec.ts`、`tests/test_capacity.py`（服务帧内同步客户端采样）、`tests/test_sampling.py`（离线验证错峰、容器去重和缺测处理）、`tests/test_anchors.py`（验证会话到期、版本及阶段授权边界）、`tests/unit/anchor.test.ts`（验证页内行框边界和高亮坐标换算）、`tests/test_host_client.py`（离线核对双用户隔离、时间重叠、服务去重、客户端归属与缺测拒绝）、`tests/unit/host-client.macos.test.ts`（macOS 专项，拦截浏览器启动，核对真实驱动的校时、保活、错序和断管）
  - M1 `tests/test_identity.py`、`tests/test_rls.py`、`tests/test_workflow.py`、`tests/test_jobs.py`、`tests/e2e/shell.spec.ts`、`tests/test_audit.py`、`tests/test_workbench_contract.py`（核对工作台 OpenAPI）、`tests/m1/fixtures.py`（内存夹具）、`tests/m1/server.py`（独立工作台进程）、`tests/m1/scenarios.py`（跨组织 HTTP 验收）、`tests/m1/leases.py`（实库锁与租约）、`tests/m1/live.py`（隔离栈、私桶与重启联调）、`tests/unit/workbench.test.ts`、`tests/unit/workbenchGuard.test.ts`、`tests/unit/workbenchHttp.test.ts`（工作台状态、守卫与 HTTP 边界）
  - M2 `tests/test_uploads.py`、`tests/test_library.py`、`tests/test_history.py`、`tests/test_ocr.py`、`tests/test_retrieval.py`、`tests/test_rules.py`、`tests/test_library_rls.py`（双组织与索引实库矩阵）、`tests/e2e/library.spec.ts`、`tests/e2e/libraryStack.ts`（沙箱页面与临时栈控制）、`tests/unit/{library,libraryHttp,history,rules}.test.ts`（字段、请求、结果与规则边界）
  - M2 `tests/m2/test_contract.py`、`tests/m2/test_materials.py`（路由与样本检查），`tests/m2/materials.py`、`tests/m2/limits.py`、`tests/m2/calibration.py`（内存样本、解码限额、固定置信度），`tests/m2/live.py`、`tests/m2/service.py`、`tests/m2/wire.py`（本地装配与 HTTP 核验），`tests/m2/assets.py`、`tests/m2/history.py`、`tests/m2/retrieval.py`、`tests/m2/expiry.py`、`tests/m2/rules.py`、`tests/m2/leases.py`（两库、召回、重算与续租）
  - M3 `tests/test_tenders.py`、`tests/test_addenda.py`、`tests/test_tender_rls.py`、`tests/test_tender_documents.py`、`tests/test_tender_extractor.py`、`tests/test_outbound.py`、`tests/m3/`、`tests/e2e/interpret.spec.ts`、`tests/e2e/{interpretStack,interpretSource}.ts`、`tests/unit/{interpret,interpretHttp}.test.ts`。复用既有锚点测试，新增脱敏输入、像素参照、隔离栈和阶段一浏览器验收
  - M3 `tests/m3/__init__.py`（隔离同名测试模块）、`tests/m3/{test_contract,test_materials,test_evidence}.py`（公开契约、样本与预标反例），`tests/m3/{materials,wire,controlled,scope}.py`（内存件、版本化响应、置信度和候选范围），`tests/m3/{projects,review,sources}.py`（选包、逐项确认与原件核验），`tests/m3/{runtime,live,observations,leases}.py`（真实工作台重启、回环服务、快照审计与租约）
  - M4 `tests/test_risks.py`、`tests/test_pricing.py`、`tests/test_decisions.py`、`tests/e2e/matching.spec.ts`（保留 M2 的 `tests/test_rules.py`，增加规则重算独立回归）
  - M4 `tests/test_matching_advice.py`（红黄建议边界）、`tests/test_match_import.py`（表格与舍入）、`tests/test_matching_rls.py`、`tests/match_versions.py`（组织与版本隔离）、`tests/unit/matching{,Http,Materials,Sources}.test.ts`（交互、接口与来源）、`tests/m4/__init__.py`（模块名隔离）、`tests/m4/{test_contract,test_materials,materials}.py`（接口与独立预标）、`tests/m4/{wire,evidence,prices,sheets,decisions,publish,recompute}.py`（阶段、证据、核价、处置与规则范围）、`tests/m4/{runtime,live,browser}.py`、`tests/e2e/matchingStack.ts`（本机装配与隔离回读）。复用 `scripts/dev/{test,build}-app.sh` 的测试和技能归档入口。
  - M5 `tests/test_trial_terms.py`（期限冲突和同值对照）、`tests/test_author_changes.py`（确认前后状态与权限）、`tests/test_effective_changes.py`（阶段一、二变更判定与正式发布）、`tests/test_outline.py`、`tests/test_sections.py`、`tests/test_tables.py`、`tests/e2e/authoring.spec.ts`
  - M5 `tests/unit/{writing,writingHttp}.test.ts`（编辑与传输）、`tests/test_authoring_skills.py`（技能输入与候选）、`tests/test_sections_rls.py`、`tests/section_races.py`（隔离、版本与迟到发布）、`tests/e2e/authoringStack.ts`（匿名管道与临时栈）。
  - M5 `tests/m5/__init__.py` 隔离模块名。`tests/m5/{test_contract,test_materials,materials,wire}.py` 核对契约和独立样本，`tests/m5/{runtime,prepare,observer,observations}.py` 装配双组织、观测技能和实库，`tests/m5/{outline,sections,late,upstream,amendments,early}.py` 复核人工门禁、回退、失租与上游失效，`tests/m5/{live,browser}.py` 串联服务和页面。复用 `scripts/dev/{test-app,build-app}.sh` 和 `AGENTS.md`。
  - M6 `tests/test_{layout,diff,render,layout_rls,layout_pagination}.py`、`tests/unit/{layout,layoutAccess,layoutHttp,layoutProof}.test.ts` 和 `tests/e2e/{layout.spec,layoutStack}.ts` 核对契约、实际转换、授权及页面。
  - M6 `tests/m6/{__init__,test_contract,test_samples,prepare,baseline,damage}.py` 提供隔离用例、冻结样本与差异对照，`tests/m6/{paper,pdf,attachments,results}.py` 独立核对原页、正文、字体与证明，`tests/m6/{wire,access,jobs,probe,records,upstream,runtime,live,browser}.py` 观测真实队列、事务、权限与前后版。更新 `scripts/dev/test-app.sh` 和 `AGENTS.md`，现有构建范围覆盖新增样式与脚本。
  - M7 `tests/test_review.py`、`tests/test_export.py`、`tests/test_offline.py`、`tests/test_performance.py`、`tests/e2e/review.spec.ts`、`tests/e2e/offline.spec.ts`、`tests/e2e/visual.spec.ts`、`tests/test_archive.py`

</details>

---

### M7 实施文件与交接

沿用上文 M1–M7 一个完整版 PR 的决定。以下为集成时按实际职责拆分和复用的路径。终审扫描、导出、归档事务分离，正式归档只在人工确认线下已投后发生。此前的临时归档夹具和排版水印草稿不作为定稿证据。

- 接入层使用 `apps/api/main.py`、`routers/{context,contract,errors,exports,jobs,layout_contract,review_contract,reviews,shell}.py` 和 `apps/contracts/workbench.json`。网页在 `apps/web/src/index.ts` 和 `ui/{archive,assistant,decompose,drafts,exports,flow,history,interpret,layoutFlow,matchFlow,matching,outline,projects,remedy,review,reviewFlow,reviewIssues,sections,settings,shell,waiver,workspace,writingFlow}.ts` 接线，样式为 `ui/{review,theme}.css`。
- 编排层为 `services/{exports,jobs,layout_tasks,projects,review_files,review_state,review_tasks,review_views,reviews}.py` 和 `application/{review,remedy}.ts`。领域层为 `domain/{consistency,errors,review,verify_text,waivers}.py` 和 `domain/{review,reviewReport,remedy}.ts`。
- 适配层使用 `repositories/{archives,database,decisions,exports,jobs,projects,reviews}.py`、`clients/{offline,review_brief,storage}.py`、`clients/documents/{finalize,layout_pdf,layout_read}.py`、`adapters/{http,review,reviewSchemas}.ts`。数据库对应 `db/schema/11_review.sql` 和 `db/migrations/007_review.sql`。更新一致性扫描说明，新增终审简报说明。构建显式核对七项。
- 测试含 `tests/test_{review,review_amounts,export,release,archive,cleanup_failures,export_rls,final_documents,offline,performance}.py`、`tests/export_lease.py`、`tests/m7/`、`tests/unit/review*.test.ts` 和 `tests/e2e/{reviewStack,reviewActions,reviewRemedy,review.spec,offline.spec,visual.spec}.ts`。脚本为 `scripts/dev/{build-app.sh,test-app.sh,demo.sh,demo.py,demo_browser.mjs}`，命令和试用说明见 `AGENTS.md` 与 [本地复验清单](../scripts/dev/local_acceptance.md)。
- 同一版重扫须更换扫描号。理由按非空白字符数核对，保留内部空白。遗留数排除绿色检查项，保留已豁免的待补充和暂不响应项。简报固定为扫描时汇总。无投标日的系统归档在列表和详情保留空值。发布后项目推进一版，已投归档再推进一版。终审页按授权报告显示成品，保持六表冻结。全量验证、实物与浏览器分列证据，容量 P3 另验。
- F9 的快填用于普通文字章。缺依据的范本单位槽位、没有对应条款的关键和技术偏离组均保留待补充，只能核对现有来源。未增加任意单位赋值或空组适用性裁决。F11 有可靠位置时核对原章节及段落或单元格，缺少旧主体或落款日依据时提供范围提示。可导出、遗留数为零和所有检查通过分别验收。

### 正式本机试用版的变动范围

| 责任范围 | 文件边界及产出 |
| --- | --- |
| 前端 | `apps/web/` 和新增 `tests/unit/`。沿用 UI、应用、领域、适配四层，接通助手对话和来源回看，调整各页分栏、表格和独立滚动 |
| 后端 | `apps/contracts/workbench.json`、`apps/api/main.py`、`routers/`、`services/`、`domain/online.py` 及相关领域端口。统一版本、授权、开关、技能调用和记账 |
| 数据 | `db/` 与 `apps/api/repositories/`。补齐只追加的出站台账、单组织并发与隔离测试 |
| 模型适配 | `apps/api/clients/` 的模型与技能客户端、`bidding-skills/`。按用途脱敏、校验响应，提供可注入的回环测试边界 |
| 持久启动 | `scripts/dev/start-local.sh`、`stop-local.sh`、`init_account.py`、启动装配与本地栈、`.env.example`。负责实例锁、存储卷、锁版工具和账号维护 |
| 试用说明 | [中文使用手册](../docs/USER_MANUAL.md)、[本机复验清单](../scripts/dev/local_acceptance.md)、本计划、[技术架构](bid-workbench-v1.architecture.md)、`AGENTS.md` 的命令摘要 |
| 联调自测 | 其余构建和测试入口、`tests/e2e/` 与实栈验收。按基线逐份校验增量，统一合入集成副本。各支线的 Python 测试按文件独占 |

## 工作顺序

### 长章节拆解与逐批回退

**本次授权变动**　按项目总管本轮授权，沿用 `feat/bid-workbench-v1`。现场记录显示前两章 `succeeded`，第三章 `rejected`，拆解任务随后在 10% 失败。没有原始响应，不能据此归因于章节长度、某个词或某种返回格式。原方案只允许业务任务在模型超时或限流且终账有效时回退。本轮将合规记账的响应拒收纳入[逐批回退条件](bid-workbench-v1.architecture.md#逐批回退与复核)，保留输入安全检查、原人工内容和确定性裁决。助手问答仍明确报错。

1. **先留修前证据。** 首组只含能在 `fe93038` 独立重放的新增回归文件。用合成样本和回环 HTTP 替身分别制造长章中间批失败、有效与无效候选混合、非空候选全部不合规，保留失败断言与脱敏计数。对旧批数或整任务失败断言逐条说明冲突，继续验证不合规内容零采纳、终账唯一、已有人工内容不被覆盖。禁止以通过测试为由削弱保护。
2. **先定端口，再并行实现。** 领域层定义 `BatchFallback` 和成果标记。适配器在字节限制内按章切成每批最多 40 行，先校验响应结构，再逐条过滤候选。服务层核对请求与终账，先登记待核范围，再继续后续批次。数据层沿用成果快照。接口和页面按当前成果显示待核范围，联调同步准备分批、故障与重试对照。文档与实现同一 PR 交付。
3. **复核上一轮评审。** [PR #15 评审原文](https://github.com/RoyJue128/smart-bidding-native/pull/15#issuecomment-8247701148)的 Bugs 项指出极短项目词可能误伤正常回复，Security 项指出下游缺少隔离检查时可能跳过复核。分别验证回包中通用短词与私有名称的边界，以及在线缺少检查能力时发送前阻断。两项均独立验证，不作为本次故障归因。
4. **合并验证。** 逐项对照[复验清单](../scripts/dev/local_acceptance.md#长章节拆解与逐批回退)和[业务处理步骤](../docs/USER_MANUAL.md#选包后拆解失败怎么办)。集中运行 `make lint && make test && make build`、`scripts/dev/test-trial.sh` 与分支门禁，分别报告实际结果、缺项和验证边界。仅在隔离实例验证原任务重试，不接触日常实例或公网模型。

### 选包拆解与待核流程

PR #15 沿用 `feat/bid-workbench-v1`，在同一 PR 交付外发内容、条款状态和人工复核界面的配套变更。目标是让业务人员在原项目续接选包后失败的任务，保留官方文件和已有操作记录。规格、审批与确定性裁决不变。

1. 在 `947d17c` 上先用合成招标文件和本机回环替身留下可独立重放的失败用例。分别验证普通业务用语误拦、敏感值混排和单行指令中断拆解。涉及旧载荷形状或范围的断言，逐项记录冲突、替代检查和新增负例，保留原安全与确定性断言。
2. 后端和模型适配共同确定按文档判定的接口。模型适配区分业务语境、需遮盖的值与危险指令。后端保留原锚点和本机规则结果，按[架构 §4.2](bid-workbench-v1.architecture.md#42-外部服务与大模型调用外发边界)过滤后续取材。前端按只读隔离标记提示逐条核对，保留原任务重试入口。
3. 联调在独立实例按[拆解恢复清单](../scripts/dev/local_acceptance.md#选包拆解失败与原任务恢复)检查同号重试、原件不变、同版水印和批量跳过，再核对七技能、问答与台账。手册只记录已核定的恢复路径。集中运行 `make lint && make test && make build`、`scripts/dev/test-trial.sh` 和功能分支门禁，分别报告自动回归与人工核验结果。独立验收和评审另行交接，本轮不部署。

### 正式本机试用版

**与原交付的差异**　保留临时演示、离线四类适配与原六阶段，补齐七项技能的受控在线调用、项目内问答、全站桌面适配和可重启的本机实例。按负责人最新决定，“系统设置 → AI 引擎与技能”允许本组织有设置写权限的成员选择 `deepseek-flash` 或 `deepseek-v4-pro`。已保存的组织选择优先于服务端 `DEEPSEEK_MODEL`，未设或空串默认 `deepseek-flash`。网页保存立即作用于后续请求，服务端配置改动重启生效，不自动换模。仍由确定性代码独立判断废标、计算 Decimal 报价、零整比、基准价及核对 0 字 Diff。定稿后由人交标，再手动归档。本轮不改规格、审批结论或云端环境。

1. **先定接口。** 构建团队主聊天统一基线和交付。后端先提供领域类型、调用装配、会话复核与 HTTP 契约。其余支线先做不依赖接口的布局、离线对照、存储和文档工作。
2. **按文件并行。** 同一团队使用上表七条执行支线，最多七条并发，依赖同一接口的工作以冻结版为准。接口变化由原责任支线处理。模型和数据接入后端端口，前端接同源接口，启动入口装配服务，手册按实物复核。各自先做局部检查，禁止同时改写共享文件。
3. **集中联调。** 联调支线从同一基线收齐增量，顺序复核迁移和登录、离线全流程、回环模型协议和台账、真实浏览器布局、持久化启停与交付文件。独占实栈和全量检查只跑一套，失败退回责任支线，修复后复测并回归。
4. **统一交付。** 本地全验与 PR 门禁通过后，在 `feat/bid-workbench-v1` 只开一个草稿 PR。同一提交的远端 CI 通过后才转待审，移交独立验收与专人代码质量评审。记录实测耗时、未验证项和人工等待。负责人本机集中试用通过前不安排上云。P3 容量另验。

**原 M0–M7 任务边界与交付**

| 对话 | 独占修改范围 | 交付条件 |
| --- | --- | --- |
| 需求主对话 | 只统筹，不写代码和文档 | 明确基线、接口版本、分工和脱敏样例，接收联调证据并组织交付 |
| 前端 | `apps/web/src/` 页面、前端编排、视图状态和适配，负责 `index.ts`、业务生成类型及 `cordis.patch.yml` | 空、加载、错误、成功四态可复现，接真实接口后核对主题、风险文字及原型截图 |
| 后端 | `apps/api/routers/`、`services/`、`domain/`、认证和存储客户端，排除下列技能编排文件。M0 独占预览适配和文档容器 | 台账、权限、事务、状态机与定点计算有单测，接口与契约一致 |
| 数据处理 | `db/`、`apps/api/repositories/`、`apps/api/clients/documents/` 和 `embeddings.py`，从 M1 起接管文档适配 | 空库与升级可复跑，组织隔离、文档锚点、索引和成品清单可核验 |
| AI 功能 | `bidding-skills/`、`apps/api/services/skills.py`、`apps/api/clients/deepseek.py` 和 `offline.py` | 技能有阶段限定、最小脱敏输入、离线结果和拒绝用例。仅通过后端外发接口调用 |
| 联调自测 | `tests/e2e/`、`tests/conftest.py`、`scripts/dev/measure.sh` 及下述跨模块测试 | 固定样本和预期，汇合后对真实本地服务跑回归，提交复现步骤、脱敏证据和修后结果 |

M1 起后端负责 `apps/api/main.py` 和工作台业务契约，前端负责页面构建源码，数据处理负责隔离栈与账号初始化，联调自测负责构建检查入口、集成副本、`AGENTS.md` 及两份规划中的变更说明。`tests/` 下的 Python 测试按文件划分。联调自测负责 `test_poc.py`、`test_guard.py`、`test_contracts.py`、`test_boundaries.py`、`test_capacity.py`、`test_performance.py` 及 M1 的身份、阶段、任务、审计、业务契约与 `tests/m1/` 联调用例。数据处理负责 `test_rls.py`、`test_ocr.py`、`test_retrieval.py`、`test_anchors.py`、`test_render.py`。AI 功能负责 `test_tender_extractor.py`、`test_outbound.py`、`test_offline.py`。数据处理负责 M3 的 `test_tender_rls.py`，联调负责 `tests/m3/` 和 `tests/e2e/interpret*.ts`。其余领域和接口测试由后端负责。联调自测对话负责编排和核对 F7 全套断言，领域测试的修订仍由后端完成。

**每批如何联调**

1. **对齐输入和输出。** 主对话先确定验收用例。M0 保留 `apps/contracts/openapi.json`，M1 起后端按 `create_workbench().openapi()` 输出 `apps/contracts/workbench.json`。执行对话只读同一契约。接口变化先暂停有关任务，由主对话协调责任支线同步样例与生成类型，再放行依赖方。
2. **并行实现。** 每批给出允许修改的具体路径和明确的交付条件。各对话先写失败测试或验收样例，再实现分配内容。一个文件同一时间只交给一个对话。主对话明确共享文件唯一写入方，联调自测接收各支线增量并保留新增文件。执行对话不得自行合并或推送。
3. **按依赖汇合。** 主对话接收文件差异、契约版本、测试输出与未通过项，逐项核对归属。依次集成数据库与文件适配、后端规则与接口、可用的受控技能、页面和回归用例。每批从已验证的上批版本升级，使用本批迁移验证空库和升级库，完成构建再交联调。
4. **真实联调。** 前端停用模拟接口，接通本地 API、数据库、私桶和任务队列。模型走明确标注的离线模式。先走正常路径，再验证拒绝访问、旧版本冲突和失败重试。改价在 M4 核对界面与数据库，M5 对照四张表和人民币大写，M6、M7 再查待复核与旧定稿失效。
5. **修复与交接。** 失败用例回到原文件责任对话，由联调自测先复测再回归。主对话核对接口与实现，整理 F 编号、提交号、脱敏证据和剩余风险。独立验收和评审收到同一候选版本，提出问题则退回本地修复并重交。每个里程碑达到退出条件再进下一阶段，完整版统一交接。

M1 从 M0 合并后的 `7debd33` 及本批起步稿开始。各支线在独立副本中只改各自的文件，按里程碑保留回归证据。每批先写验收测试，再实现并跑全量回归。数据库迁移随声明式 Schema 提交，同批验证空库与上一版本升级。偏离计划同提交更新本文，架构变化同 PR 更新架构文档并说明理由。代码合并后经后续 PR 将架构摘要补入 `AGENTS.md`「目录与架构」，全文保持一页。

**合并与部署分开控制。** 主分支已接入同版本预发门禁。功能和修复 PR 合并后仅进入本地回归。完整版经负责人本地试用通过后，预发入口核对同版本记录和放行授权。生产另行授权。

### M0 · 技术 PoC 与骨架门禁（预估：6.3–13.6 小时）

**本批退出条件变更。** 2026-12-30 项目负责人经 S0 转达决定，原定三项均通过改为 P1 两轮干净构建与真实预览、P2 权限与离线验证和工程检查通过后即可提 M0 PR。P3 同机容量未验证（因目标服务器规格暂缓，待定规格后再补测）。该决定仅允许在本批独立验收、评审并合入后推进 M1，不构成容量达标或上云许可。

1. **构建与预览**。锁定[候选提交](bid-workbench-v1.architecture.md#2-技术栈与锁定版本)，干净环境构建两次，验证 `./client` lazy-CJS 自定义插件、从条款跳到 `ui-sidebar-documentpreview` 指定页/框及带水印回显。检查实际导出入口、包清单、锁文件，禁止漂移跟随上游分支。
   - 2026-12-30 负责人批准 M0 正式验收使用 [pnpm 精确版本清单](../apps/web/pnpm-workspace.yaml)。仅对已核对 SHA-512 的 35 个 DSH 包的 `0.4.0-rc.2` 版本免除发布等待。其他包和版本仍须满 1440 分钟。本地、CI 和容器均使用相同清单、冻结锁及禁用安装脚本的配置。升级不得沿用例外。
2. **裁剪与离线**。逐项核对后端实际启用的插件、工具以及可达路由。用本地接收器验证 UI 和工具同一阶段校验，未登录、非白名单、未确认越阶段、文件内指令均被拒绝。模拟出站只允许脱敏字段，每一次有记录，断网、无密钥和主动离线均零模型请求。日志与报错无原文。守卫或记账失败就阻断外发。
3. **单机容量**。按负责人 2026-12-30 在事项 143 的决定，P1 两轮干净构建和真实预览、P2 权限与离线验证依次通过后，在 P3 补测时用 macOS 本机沙箱浏览器操作。按[架构 §8](bid-workbench-v1.architecture.md#8-首步-poc-验证清单与回退门禁)单列客户端采样结果，服务仍按原限额先测应用组，再叠加数据与检索服务。目标规格待定，核实后按目标 CPU、内存上限复测。
   - 构建文档镜像时，从 `approved/gl` 离线校验 Debian 12 arm64 的 `libgl1`、`libglx0`、`libglvnd0` 三包及所需运行库。OCR 实际加载和识别仍待验证。
   - DSH、FastAPI、本机 OCR、带中文字体的 LibreOffice 同驻，叠加组计入本地 Supabase 和嵌入等常驻开销。先单并发，再叠加两名内部用户操作、扫描与导出，记录各进程及整机内存峰值、队列等待、首个进度、耗时与失败次数。排队限流后须无 OOM、无任务丢失、满足规格 §8 的适用时限。结果逐项记录通过、失败或未验证。未取得目标规格仅报本地测量，不宣称目标容量通过。缺口先由团队核实，云上实测只能在负责人本地验收通过后进行。
4. **工程骨架。** 建前后端四层目录、依赖约束与接口样例，先验证一条违规依赖能被拦下，再接入 Ruff、mypy、ESLint、tsc 和体量检查。把业务 Lint、测试和构建接入 `scripts/dev/` 三个可执行入口，补 `AGENTS.md` 命令。构建或资源阻断时先缩减非必要插件、错峰处理，重测仍失败则带证据提交 §7.1 方案 B 回退评估，交负责人决策。安全边界不可降级。
   - 在 macOS arm64 的隔离副本预置锁版 Node、Playwright 和 Chromium，将 `PLAYWRIGHT_BROWSERS_PATH` 指向已核验的浏览器缓存绝对路径。在仓库根单独运行 `apps/web/build/runtime/bin/node --test tests/unit/host-client.macos.test.ts`，缺前置须报错。此项只验证控制帧，不能作为 P3 实测证据。
5. **完成标志与命令。** `scripts/dev/measure.sh` 附 P1 两轮和 P2 的脱敏结果，`make lint && make test && make build` 全通过。PR 另列 P3 未验证及补测条件。完整业务性能在 M7 验收。

### M1 · 登录后新建项目并安全续接任务（预估：4.8–10.2 小时）

接入 Supabase Auth、组织成员、私有存储、五态状态机、审计和持久队列。建号、停用和重置只走受控管理路径。先打通双组织测试，再接入 P0、P1、P4 外框、P5 操作与外发记录和后台任务。项目支持搜索、筛选、六段进度、风险计数、倒计时与切换。接入单一助手的对话/任务区、只读状态与离线提示条，未交付的技能保持不可用。

1. 先写能复现未登录访问、组织隔离和非法阶段转换的失败测试，再实现领域规则。
2. 后端按契约接入双组织访问策略，打通会话、项目、队列与设置，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。登录失败后重试，创建项目并刷新。
4. **完成标志与命令**。在同一候选版本执行 `make lint && make test && make build`，随后运行 `scripts/dev/test-app.sh --m1-local`。缺镜像、浏览器或真实服务时保留未验证状态。未登录只能访问登录和健康检查。同组织可共享，另一组织无法读取项目、文件或任务。M2 建索引后补测向量隔离。手点、直达 URL、助手都不能越级。刷新、取消、重启再试只生成一次业务结果。后续每次加表和路由都扩充同一套隔离用例。
5. **复现边界**。两个组织各用临时成员，同组织两人复用同一请求号各建一项。正常建项先只读审计确认自动完成，避免任务查询唤醒原队列后误判。取消和停用场景先由服务层建待执行任务，在首次查询前操作，重启工作台再刷新。页面用已领取的任务验证取消、重试和刷新。实库验证缺租约、等待行锁跨过到期点时拒绝发布并回滚，有效租约只发布一次。离线操作有审计，外发记录为零。

### M2 · 企业知识库与历史投标书冷启动（预估：4.7–10 小时）

共用上传校验、锚点解析和本机 OCR。P2 按企业信息与证照、资质与检测报告、业绩合同、供应商与产品参数、公共方案与模板分组。低于 85% 的字段标黄，左原件右字段复核，确认才进有效索引。证书默认提前 60 天提示，合同核对盖章、签订日期与供货范围页。P3 实现历史上传、双来源与投标结果筛选、统计、改标记、预览与删除。按章清洗旧甲方、旧项目名与编号、报价、日期，验证后才可检索。P5 先接开放参数与知识库重算。

1. 先写能复现证书到期边界、缺页与历史内容清洗的失败测试，再实现领域规则。
2. 后端按契约接入本机解析、资料版本、清洗和检索，同步限定可召回状态，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。复核扫描件，更新资料并查历史块。
4. **完成标志与命令**：`make lint && make test && make build` 通过。84.99% 与 85% 分界明确，证书过期、临期、缺页可追溯。覆盖、更新和删除须二次确认、写审计，旧索引失效并切走已删详情。历史原件和可复用块分离，清洗存疑的块不能进入召回结果。

**M2 接入与验收。** 构建后运行 `scripts/dev/test-app.sh --m2-local`，同一隔离栈分组执行。用固定解析结果核对置信度分界，另用扫描图和 Word 文件走真实无网处理。受控延迟解析跨过首个 60 秒租期，实库核对续租、版本、迟到发布与停止。对照同词不同向量、相关项与干扰项，并区分接口不可见和索引实际撤销。分别验证首次已过期、跨日失效、到期当天和临期。跨日用临时库同版日期前移，在原索引仍存时先核对有效来源视图，再以 `limit=1` 检查召回和按需清理。M0 暂缓的同页 OCR 对照在 M2 完成，选型证据见架构 §2，P3 容量仍未验证。沙箱浏览器走正式上传、复核、双栏预览及二次确认。系统归档由服务层写入合成成品，定稿入口留到 M7。规则重算先验知识库，F13 进行中项目重算由 M4 接续并实测。

### M3 · 新建、选包、拆解和阶段 1 确认（预估：5.2–11 小时）

上传置顶，元数据选填。解析后人工选一个包，保留公共条款，硬扫星号、否决词、金额日期及表格。分章抽取只补候选，按包、来源锚点与约束去重。落项目卡、红线、评分、资格、供货参数和第六章官方范本六张底表。P4 按原型 12 板块展示，点击章/条/页定位高亮。补遗按原版本增量比较，保留差异和旧锚点，重开受影响确认，联动下游。

1. 先写能复现跨包污染、低置信度误确认和重复补遗的失败测试，再实现领域规则。
2. 后端按契约接入任务到选包的检查点、六表、锚点与确认历史，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。在预览中定位原文，更正字段，刷新核对更正、原件与审计。
4. **完成标志与命令**：`make lint && make test && make build` 通过。两包数据隔离，原型第二包限价 165 万、报价 148 万仅作交互回归。批量确认限非关键且置信度 ≥85% 的项，红项和低置信度项逐条核对。重复导入同一补遗不重复建条款，过期任务不覆盖新版本。

**M3 接入与验收。** 保留 M1 无文件建项和后续补传。空项目及待选包项目的页面、直达地址和助手均不能开始解读。整本也要人工选择。扫描、选包与补遗由独立任务处理，失败重启后按原任务号重试。补遗中的独立纯章标题不产生变更，实际内容定位不明时保留原版，人工消解后才可推进。原文页成功加载后，保存校正前须提示本次同时确认当前条，刷新和审计均可查证，整阶段仍需另行确认。

同一次构建后运行 `scripts/dev/test-app.sh --m3-local`。脱敏主样本用于构造两包 PDF、显式换页 Word 和纯图页。核对双组织、私桶、六表出处、校正与撤销、补遗重放、同序号不同文件定位及重确认。受控输入验证 OCR 0.8499 / 0.8500 与候选 84.99% / 85.00% 的分界。真实本机规则与模拟模型协议分列，交互和解析结果不得当作外部模型、识别准确率或 P3 容量证明。F13 进行中项目重算在 M4 接续，定稿归档在 M7 验收。

### M4 · 阶段 2 排雷、报价与四选一（预估：5.6–11.8 小时）

先用配套样本写「证明」中 F7 表的断言。按废标红线、资格与资质、评分项、技术参数、报价与零整比五组左右对照，规则先算，按组织向量与关键词召回，只有红黄缺口可请求解释。网页和 CSV/XLSX/XLS 共用字段、单位和精度校验，显示行级错误与变更预览，确认后整批入库。补素材后重算，查历史可选清洗块，暂不响应至少 8 字理由并转终审，人工说明只作记录。对价格和取舍逐项留痕。P5 保存参数后按版本重算知识库和进行中项目。

1. 先写能复现资格与业绩重复计分、超限和人工说明误放行的失败测试，再实现领域规则。
2. 后端按契约接入资料与条款匹配、定价、导入事务和审计，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。先改一笔单价，再导入一份含错行的表格。
4. **完成标志与命令**：`make lint && make test && make build` 通过。离线断言全部通过，绿项零请求。说明或复用历史后红项仍在。超限、规则重算结果变化或上游补件触发相应复核，报价与后续表格同源。重算失败可重试，旧结果不得当作新结果用于定稿。

**M4 接入与验收。** 沿用 M3 的原件、人工确认和选包，合同的签约日期、电压与业务范围在本阶段由人补核，按资料版本及关键页绑定。技能只收规则和缺口代号，本机候选不参与合规、计价或确认。手编由页面预览，导入先经服务端预检，试算使用单独的只读操作。两种保存路径均复核版本和舍入选择。

同一次构建后执行 `scripts/dev/test-app.sh --m4-local`。实库分别验证底层取 1 条和服务取 3 条时截止日过滤先于排名截断，再以主样本原截止日和两包 PDF 对照 F7。核对同版发布只写一次报价，拒绝旧领取版本时任务与结果一起回滚。浏览器验证证书与合同混选、回填重算、改价、错误行、导入、试算、原文核对及裁决。F13 用同组织在编、复核、无旧结果项目核对重算与报价保留，对比其他组织、未确认、已中止、已归档及终审确认记录。未来截止日副本仅检验筛选和补遗。临时库状态对照不替代 M7 定稿归档，P3 容量仍待验证。

### M5 · 阶段 3–4 锁定大纲与人工正文（预估：5–10.8 小时）

锁定第六章一级目录。二三级节点可增删、改名、调序、绑定材料及评分项。按去重后的评分项集合计算覆盖，缺项可定位。文字章只取已确认引用与清洗通过的历史块 Top-3，建议流入独立草稿区，人工逐段追加或二次确认覆盖。缺数据写黄色 `【待补充：说明】` 并支持清单跳转。官方范本按字段套打，四种表格由后端渲染。每次保存创建新版本，回滚复制旧内容为新版本，重新逐章确认。

1. 先写能复现重复覆盖、并发写入和金额漂移的失败测试，再实现领域规则。
2. 后端按契约接入大纲、模板、章节、快照和模型建议的隔离写入，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。删章、恢复旧版，核对正文与助手建议互不覆盖。
4. **完成标志与命令**：`make lint && make test && make build` 通过。漏一评分项、缺必答章或空标题均挡住阶段 4。晚到的建议不覆盖手改正文。并发保存报告冲突，回滚保留旧版并标黄下游。改数量或单价后，表格、大写与总价一致，缺值不能猜填。

**M5 接入与验收。** 同一构建后执行 `scripts/dev/test-app.sh --m5-local`。在 M4 脱敏双包原件上补入法定目录、另包对照与有冲突的试运行期限。核对范本和证据水印、空标题与去重覆盖、人工正文与草稿隔离、任务持有期间修改和回滚、历史版本与审计。按五台整机每台增加 100 元独立核对合计从 462.00 万元变为 462.05 万元。三项本机技能说明随原清单逐项归档。冲突只提示人工核实，历史块不构成本项目事实，未验证外部模型。

用独立项目区分首次编写和确认后的实质修改，另设同文另存对照。改已确认大纲重开阶段三，四至六全部待复核。改已确认正文重开阶段四，五、六全部待复核。核对实际状态、业务审计、当前版本和三入口权限。

阶段四确认后，分别保留第五阶段未启动和在临时库启动的前态。正式回退追加正文版本，五、六阶段均标黄待复核。点击、直达和助手请求仍须校验所有前置确认。启动对照只验证状态与操作权限，真实排版留 M6，定稿归档留 M7，P3 容量另列。

**实现与原架构的差异。** 已确认的上游发生实质变更时，正式发布遵循规格第 91 行，全部下游待复核。原架构的未开始下游锁定语义仅用于普通重开。保留 `tests/test_workflow.py` 的普通重开断言和 `tests/test_addenda.py` 的补遗局部计算断言。实库分别对照待核补遗和人工生效、阶段二首次报价和确认后改价。已确认报价按原值显式提交走普通重开，未启动下游保持锁定。仅规则换版且重算等价时，原确认和裁决保留。核对接口、项目阶段、依据版本和三入口权限。

F9 在已确认后明确另存同文也会产生新版本，旧确认不沿用，五、六待复核。同请求重放、未采纳草稿、轮询及重复确认不多写正文版本。已确认大纲原样提交不触发整段复核。

### M6 · 阶段 5 排版与逐字复验（预估：5.2–11.2 小时）

冻结已确认的章节、确定性表格和附件版本。按架构 §5 拼装 DOCX，提供页面、字体、行距、签章位与 A4 三区预览。样式建议只能更改版式。重新抽取成品文本，与阶段 4 基线逐段比对并展示差异位置。草稿二次确认后导出，逐页加「草稿-仅供内部核对」水印。

1. 先写能复现漏字、漏附件与段落换序的失败测试，再实现领域规则。
2. 后端按契约接入冻结版本、拼装、复验、转换队列和证明存储，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。切换版式并点开差异，检查预览和附件顺序。
4. **完成标志与命令**：`make lint && make test && make build` 通过。仅换版式正文零差异，篡改一字、调换段序、漏一个表格单元格或缺附件均拦截并定位。改排版参数触发阶段 6 待复核，转换失败可从检查点续跑。

**M6 实施与复现。** 复用 M5 双包、正式四阶段确认、已复核证书与合同。运行工程检查后执行 `scripts/dev/test-app.sh --m6-local`，使用两个组织的临时栈、实际私桶、无网 `bid-m3-tenders:1` 和沙箱浏览器。大纲和正文使用本机规则，阶段五的建议只改样式，偏离表沿用已确认的确定性表格，阶段五不调用偏离技能。

离线复现先按 `apps/api/uv.lock` 为当前平台准备 python-docx 1.2.0、lxml 6.2.1 的原始 wheel 及带 SHA-256 的清单。继承 M5 环境时可用 `uv --no-config --offline --no-python-downloads --no-cache pip install --python apps/api/.venv/bin/python --no-index --find-links "$WHEELS" --no-deps --no-build --require-hashes -r "$WHEELS/docs-locked.txt"`，其中 `WHEELS` 为本次已核对的本机目录。随后执行 `uv --no-config --offline --no-python-downloads sync --project apps/api --locked --no-build`。本轮在 macOS arm64 与 CPython 3.12 上先从缓存准备再锁定同步。lxml 的初始解包缓存缺少原包哈希，随后单独核对两份原始 wheel 与锁文件，并逐字节核对当前安装的 123 项和 173 项有效载荷。包、清单和转换产物均不入库。

联调从成品 DOCX 按真实段序和单元格复算文字与摘要，保留空段、空格、金额和大小写。将目录域缓存与 PDF 书签、中文标题和页序核对。原件按授权页重绘后对照 DOCX 媒体与 PDF 图像的尺寸和 RGB 内容。字体证据限正文和表格中文字符对应的实际嵌入流及字形号，所选字体、实测自述名和替代提示分列，不能推断地区字形标准或原厂合规。硬性字体识别限已确认的本包或公共明确条款。原件和成品私桶读取单件上限 50 MiB。

本轮在上边距 2.20 厘米、宋体、1.25 倍行距、保留签章位的样本中复现报价行跨页导致的文字错序。修复后用相同输入重新装配，正式转换重试复用新检查点。19 页样本的 129 处内容、4 张附件图与原输入一致，正文与表格的 893 个非空白字符顺序、12 个目录目标页均相符。DOCX 逐项原文及 SHA-256 另行核对，分页回归覆盖可整行换页与超高行。

故障对照在装配预排前和 DOCX 检查点后分别中断，重试分别重新装配和复用原 DOCX。控制失租、重领及正文改稿时序，核对旧任务不能发布。真实排版确认后回退正文与 M5 的临时前态分开记录。分页、水印、配置和字体缺证使用受控撤证，文字、单元格、整页缺失和图像不符使用改动后的真实文档。同一确认请求重放不重复读成品或记审计。M7 终审和正式归档、P3 容量各自另验。

### M7 · 阶段 6 终审、导出与归档（预估：8.8–19.2 小时）

跑齐五类终检，生成一页简报和待处理、高风险、已闭环、遗留问题四项统计。问题可回跳整改再返回终审。先检查阶段 1–5、Diff、扫描版本和至少一种导出格式。红项须逐条整改或人工填写至少 8 字豁免理由并二次确认。豁免绑定本次问题和版本，导出首页附《未闭环风险自查提示页》。文件、审计和不可变快照均就绪才可下载。完成定稿后支持二次确认归档，区分线下已投与中止弃标。接通无密钥演练和全链路回归。

1. 先写能复现豁免过期、少选格式和重复发布的失败测试，再实现领域规则。
2. 后端按契约接入版本化终检、决定、快照与归档事务，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。试红项回跳、双格式选择和归档，串起完整本地试用。
4. **完成标志与命令**：`make lint && make test && make build` 通过。另用 `scripts/dev/demo.sh` 在独立演练库复现，不重置其他数据。上游变动立即使旧放行失效。重复导出请求不重复生成快照，失败不暴露半成品。DOCX/PDF 单选和双选均验证首页、正文、表格及附件。中止项目退出活跃列表和切换器，不进历史库。向独立验收和代码评审环节提交测试证据及复核清单，最终交标由人操作。

**本地交付与负责人集中验收**

**交付条件。** M0–M6 逐批完成，M7 终审与导出联调通过。主对话按锁定依赖在负责人本机启动候选版，准备仅本机可访问的入口、样本、版本号和一页清单。联调自测复跑 F1–F15、双组织隔离、离线演练和异常恢复，再将同一版本交独立验收和评审。收到通过结论且影响使用或保密的问题全部闭环，才交负责人集中试用。

**一次试用，一个项目。** 全程使用脱敏样本，不用生产凭据。由团队提前准备同源可检索 PDF、企业资料和历史方案块，保留空白项目让负责人亲自创建。

1. 上传招标文件，核对 488 万元限价、第五章 `*1` 与 `*3` 和第六章表 5.1 的关联。点击出处，查看页码、高亮和水印。试一次批量确认，确保红项与低置信度项仍需逐条确认。更正一个提取字段后刷新，核对改动保留且原件不变。
2. 核对过期证书、缺页合同及历史材料。改一个报价分项，检查合计、人民币大写和后续表格。逐步通过大纲、正文、附件与排版，核对正文零字变化。
3. 试一次带未处理红项的定稿导出，应被阻断。按提示整改或逐条人工豁免后再导出 Word 和 PDF。检查有豁免时的风险首页、原件页序、金额与归档记录。

**本地通过才上云。** 负责人在需求对话或事项中明确确认该版本本地通过，记录版本、日期、结论和遗留项。失败则留在本地，构建团队修复并全量回归，交独立验收复核，负责人只复核受影响部分并确认修订版。未回复、仅合并 PR、团队自测通过都不能放行。确认后由发布负责人将同一版本部署至阿里云预发，复测后另请负责人授权生产。期间新增费用、变化的数据边界或整体技术方案先单独报批。

---

## 风险

| 编号 | 风险描述 | 可能弄坏什么 | 严重度（高/中/低） | 兜底与回滚措施 | 已排除的备选方案及原因 |
| --- | --- | --- | --- | --- | --- |
| R1 | 插件无法裁剪或单机内存不足（最高风险） | 助手可能越权或解析、导出中断 | 高 | 干净重建、核对工具清单和模拟出站、限额并发试验。失败停在 M0，保留独立 API 与隔离用例 | 先验证已批 DSH。自研 Next.js 增加对话与预览成本，仅作为待决回退。云 OCR 会让原图外发 |
| R2 | 代码合并触发提前部署 | 本地未验收的版本进入云端 | 高 | 首次合并前复核发布放行条件，缺记录、版本不符或验收未通过均停在本地 | PR 审批与负责人本地试用分别留证，不把合并事件当作上云许可 |
| R3 | 错误选包、补遗或规则版本 | 过期要求仍显示合规 | 高 | 保留锚点和输入版本，按包回放差异。找不到唯一映射时标黄人工确认。配置恢复上一有效版本并重算 | 保留关系约束、硬扫与参数白名单。自由公式和纯模型判断无法稳定重放 |
| R4 | 权限或历史清洗遗漏 | 原件越界或旧项目内容混入新标书 | 高 | 双组织用例覆盖私桶、下载、检索、任务与助手。清洗失败隔离，撤下索引再重建，外发失败关停模型通道 | 沿用单库和本机处理，避免图数据库双写与未清洗片段共享 |
| R5 | 并发覆盖、舍入误差或转换丢字 | 人工正文丢失、报价不一致、成品失真 | 高 | 章节版本冲突拒写，按旧版重建新快照。逐项重算价格，逐段对比成品，失败保留最后一个通过版本供核对 | 采用版本快照与确定性表格，避免全文自由重写和浮点累计误差 |
| R6 | 终审后修改或重复请求 | 过期放行、重复归档或误发半成品 | 高 | 绑定输入版本与请求标识，发布前再校验，失败产物隔离，旧快照只读。迁移先增后切，预发验证备份恢复，回退应用时保留审计与已定稿文件 | 仅依赖界面禁用按钮或成功提示无法约束并发与重试 |
| R7 | 接口变化、同一文件冲突或并行资源不足 | 两端返工、工期推迟 | 中 | 主对话串行更新共享文件，版本同步后重跑接口用例，按可用并发重新排时 | 避免多个对话同时写同一文件，防止覆盖手改或基线漂移 |
| R8 | 单批拒收中断整章，或错误地放行不可信结果 | 漏审条款、错误采纳或账实不符 | 高 | 请求和终账逐笔配对，原批次标记待核，权限、版本、租约或记账异常即停。重算后复读当前成果 | 整章重发会重复调用，单看任务完成状态也无法找到待核内容 |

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
| F10 | M6 拼装与复验 | `tests/test_layout.py`、`tests/test_diff.py`、`tests/test_render.py`、`tests/test_layout_pagination.py`、`tests/e2e/layout.spec.ts`。段序、单元格和字数逐项比对，错一字即停，附件页序正确 | P4 阶段 5 A4 三区预览、差异定位和草稿水印 |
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

- **页面证据**。按原型截 P0 登录、P1 项目与归档、P2 双栏复核、P3 方案块、P4 选包与六表及阶段 1–6、P5 四页签。覆盖 1280×720、1280×800、1440×900 和 1920×1080、系统/浅色/深色、侧栏 240/58 px、48 px 顶栏、助手收展。用脱敏样本产生的实际状态或测试夹具触发空、加载、出错、成功，核对三业务入口、七组文件、唯一主按钮、中文提示、风险图标与文字、无横向溢出。原型四态开关只用于验收对照。
- **性能证据**。先在本地按目标限额分别记录 1、2 人操作，常规交互 P95 ≤1.5 秒。主样本是重构文本，另用同源内容分页生成并核对实际 144 页的可检索 PDF，解析 ≤90 秒，首次进度 ≤10 秒。分别计时确定性合规重算、三大雷区扫描、0 字 Diff，每项 ≤2 秒。OCR 与格式转换另报耗时和内存，不混入纯文本解析。

**正式本机试用版补充追溯**　按[复验步骤](../scripts/dev/local_acceptance.md#仅验收人员)在同一候选版本留证，各项明确通过、失败或未验证。

| 需求 | 核验方法和退出条件 |
| --- | --- |
| F1、F2、F15 | 临时演示与持久实例隔离。停机建号、增员、重置、停用，检查原会话和旧密码失效、角色隔离、锁占用拒绝。正常停启后核对项目、原件和定稿仍可访问。隔离旧库从 007 升级并重放 008，复核原件字节、组织偏好、审计和旧账空型号 |
| F5、F12、F14、F15 | 以回环 HTTP 替身逐一核对七技能和助手问答的请求头、最小载荷、响应结构、超时、失败、限流、同号冲突和中文提示。逐次核对发起与唯一终态。前账失败零发送，终账失败零采用，未配、旁路、越权或没有安全行时零外发。混合文档仅允许本次授权范围内的安全内容出站 |
| F5–F9、F11、F12、F15 | 长章跨批、补遗、单条舍弃、单批回退与硬阻断分别留证。核对真实发送次数和每批终态，逐项定位待核成果，刷新和重算后检查标记、锚点、人工正文、确定性算价及放行条件。助手失败不得生成替代回答 |
| F1–F6、F8–F13 | Playwright 实页覆盖登录、项目、双库与 OCR、全部阶段、设置和助手。四档视口检查长表、长标题、双栏、滚动、弹窗、来源高亮和底部操作，1280 宽展开侧栏后账号和退出均可见可用。另做 105% 视觉视口对照 |
| F3、F6–F9、F11、F12 | 按[架构 §4.2](bid-workbench-v1.architecture.md#42-外部服务与大模型调用外发边界)核对技能取材。问答至多三项要求与来源依次对应。拒绝冒用引用和传入本机线索。新增条款待核，缺证据不作承诺，原件、未经处理的正文、个人信息、真实客户名、凭证值、报价数字和固定表格零外发。复核扫描只用已判问题，简报只用统计 |
| F5、F6、F12、F15 | 对照原失败任务与修订版重试回执，核对任务号、所选包、原件摘要和六表。验证仅替换出站副本中的敏感值与客户名（含公开招标人），同轮代号一致，本机授权展示、锚点与正式导出的实际名称不受影响。逐项验证跨行及跨章隔离、正常条款保留、补遗及下游不再取用隔离内容、隔离条款禁止批量确认和红项不降级 |
| F12–F15 | 验证两值白名单、权限、组织隔离、并发写冲突、同事务业务审计、刷新和重启保留。离线保存不改旁路、零请求。问答及七技能按实际型号逐笔核对外发记录，切换后旧请求仍按原型号结账 |
| F1–F15 | 保留既有 853 项离线测试及断言，新增用例另计。用假账号从登录完整走到双格式下载和手动归档。演练不连接公网模型，回环通过不代表线上可用 |

### 2. 提 PR 前必跑清单
- 逐条自查 `team-coding-standards` 所有 **【强制】** 项（四层边界、单文件≤300行/单函数≤50行/嵌套≤3层、注释与脱敏日志、类型与定点数精度）。
- 运行 `make lint`（必须以 `LINT OK` 结束）并原样贴出最后几行输出。
- 运行 `make test`（必须以 `ALL CHECKS PASSED` 结束）并原样贴出最后几行输出。
- 运行 `make build` 验证构建通过。

依据 `team-coding-standards` 强制项。从 M0 起接通现有 CI 的 `make lint` 和 `make test`。由 `scripts/dev/` 在锁定依赖的环境内执行，无需改受保护工作流。工具缺失、检查失败或业务测试未运行均返回失败。主对话在每次提 PR 前逐条自查并附结果，独立评审按条款复核，违规先修再合。

**M6、M7 排版回归的 CI 准备补充。** 干净的托管机没有本地 M3 镜像。GitHub 托管 Linux x86_64 的默认测试由 `scripts/dev/test-app.sh` 在锁版检查后调用 `scripts/dev/prepare_ci_layout.py`，复用文档 Dockerfile、已锁定的 PyMuPDF 和原转换模块。只在作业内补齐 Office 和原页光栅化能力。实际转换仍走原无网容器和全量文档断言。该准备不覆盖 OCR、独占实验或本机实栈验收，复现步骤见 [本机试用与复验](../scripts/dev/local_acceptance.md)。

| 检查 | 必须满足 |
| --- | --- |
| Python | Ruff 格式检查、静态检查、导入排序和圈复杂度，mypy 严格类型检查。核心模块及公开接口完整标注类型 |
| TypeScript | Prettier 格式检查，ESLint 检查导入顺序、圈复杂度、嵌套和新增 `any`，TypeScript 开 `strict` 并运行 `tsc --noEmit` |
| 结构与体量 | `check_dependencies.py` 和前端导入规则拒绝跨层反向引用与环。`check_limits.py` 检查文件 ≤300 行（仅纯类型定义或生成文件例外）、函数 ≤50 行、条件嵌套 ≤3 层。两种语言的圈复杂度项目初值建议 ≤10，超限按职责拆分 |
| 业务与接口 | `test_boundaries.py` 覆盖禁止依赖，`test_contracts.py` 核对 OpenAPI、生成类型、错误结构与样例一致。金额、费率、税率、评分使用 Decimal 或最小整数单位，覆盖零值、等于上限、刚超限、临期前后及无效输入。核心规则不连数据库或网络即可单测 |
| 人工复核 | 按架构 §1 检查命名、注释、异常、脱敏及单一职责。禁止用忽略指令隐藏问题。确有必要须同行说明理由并经评审确认，项目例外在 `AGENTS.md` 说明。不得跳过、删改原测试使结果转绿 |

- **本次规划**。运行 `git diff --check`、`make lint`、`make test`、`make build` 以及 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch plan/bid-workbench-v1`。两份修订稿均为待审批，待项目负责人明确确认本次修订，再按届时生效的仓库门禁办理状态更新。本批只验证文档、制品链与现有治理测试。
- **实施各批**。按本批清单准备本机隔离栈，M1 由 `scripts/dev/test-app.sh --m1-local` 启停本轮临时服务。运行 `make lint`、`make test`、`make build` 和 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch feat/bid-workbench-v1`。M0 起用 `scripts/dev/measure.sh` 保存脱敏测量结果，M7 用 `scripts/dev/demo.sh` 复演无密钥全流程。业务测试入口必须实际运行已落地的测试，失败不得跳过。PR 原样附验证输出，标注未通过项与偏离。
