# Plan: 智能标书工作台第一版
作者：S3-构建工程师（只读规划模式产出）｜审批：项目负责人｜状态：已批准｜日期：2026-12-30

<!-- 标准：一个没看过这段对话的工程师，光凭这份计划和 architecture.md 就能按顺序完成实现、排期核对与验收。 -->

## 里程碑与排期总表

**从开工到完整版本可在本地试用，预计净历时 45.6–97.8 小时。** 这是同一个构建团队的初估，包含本地构建、联调、自测、修复复测和试用环境部署。还没有执行数据。实际交付时间须加上阻塞下一步的外部等待。

| 核算项 | 小时 | 如何理解 |
| --- | --- | --- |
| 构建团队累计投入 | 67–134 | 主对话与执行对话主动工作的时间相加，含并行部分 |
| 并行后的主动工作历时 | 36.7–73.4 | 每批先定接口，取并行任务中耗时最长的一条，再顺序集成和复测 |
| 本地机器阻塞时间 | 8.9–24.4 | 等构建、测试与本地冷启动，只计无法并行消化的部分 |
| 到本地试用的净历时 | **45.6–97.8** | 主动工作历时加机器阻塞时间，累计投入不再相加 |

[规格 §7.3](../specs/bid-workbench-v1.spec.md#73-阶段三-plan-首步-poc-门禁与部署路径)另有 **1–2 天**首步验证窗口。若按连续自然时间预留整个窗口，用 24–48 小时替换 M0 的 6.3–13.6 小时，预计 **63.3–132.2 小时**，再加外部等待。验证窗口按需使用，不能到期自动放行。

**交付边界。** 两份修订稿经负责人确认、合入并明确启动开发后开始计时。各批在本地联调并交接，完整版本在负责人本机启动且复测通过后，提供地址、脱敏样本和一页清单。负责人从上传一份招标文件、核对拆解和原文开始集中试用。明确通过该版本后才安排阿里云预发，生产另行授权。

**外部等待单列。** 每批独立验收、代码评审和负责人合并是前置条件。交付前还须拿到同版本独立全量验收与评审结果。这些环节由构建团队向外移交，不占开发对话，耗时未承诺。按提交验收至可以继续的实际阻塞时段计，重叠区间只算一次，扣除已计入的修复和复测。等待机器规格、外部服务恢复、资源批准及本地试用环境可用也按实顺延。负责人试用、反馈修订与云端发布另排。

| 里程碑 | 核心交付目标 | 覆盖需求（F 编号） | 前置依赖 | 预估工期 | 验收与退出标准 | 可独立合并 |
| --- | --- | --- | --- | --- | --- | --- |
| M0 | 技术前提 PoC、工程骨架与 CI 门禁 | F1、F5、F12、F14、F15 的前提 | 两份规划获批合入且负责人明确启动 | 6.3–13.6 小时 | P1 两轮、P2 和质量检查通过。P3 按负责人授权延期补测 | 是 |
| M1 | 登录、项目、任务、设置与助手外框 | F1、F2、F5、F12、F14、F15 | M0 | 4.8–10.2 小时 | 两组织互不可见，三种入口同判，重试仅一份结果 | 是 |
| M2 | 企业资料、历史库与本机 OCR | F2、F4、F13、F15 | M1 | 4.7–10 小时 | 五类资料与两种历史来源可区分，未复核、未清洗或失效项零召回 | 是 |
| M3 | 拆解、选包、补遗和阶段 1 | F2、F3、F5、F6、F12、F15 | M2 文件处理 | 5.2–11 小时 | 六表可追溯，错包为零，补遗增量可复核，批量误确认为零 | 是 |
| M4 | 阶段 2 匹配、裁决和报价 | F5、F7、F12、F13、F14 | M2 资料、M3 条款 | 5.6–11.8 小时 | F7 全部断言通过，红项无静默放行，导入错误零写入 | 是 |
| M5 | 阶段 3–4 大纲、正文与版本 | F5、F8、F9、F12 | M4 确认 | 5–10.8 小时 | 评分项覆盖 100%，必答齐全，空标题 0，四表同源，回滚留痕 | 是 |
| M6 | 阶段 5 整本排版与草稿 | F5、F9、F10 | M5 正文基线 | 5.2–11.2 小时 | 正文增删 0 字，附件齐序，篡改一字必拦截 | 是 |
| M7 | 阶段 6 终审、导出、归档与本地交付 | F2、F5、F10–F15，回归 F1–F15 | M6 成品证明 | 8.8–19.2 小时 | 五检与双格式通过，完成本地全量回归，交付可复现试用版 | 是 |

各批在前置合入后独立验证，统一运行 `make lint`、`make test`、`make build`，未完成的后续功能不开放。每次只合一批，顺序复用 `feat/bid-workbench-v1`。除本次明确延期的 P3 外，M0 任一关键项失败或未验证，按[架构 §8](bid-workbench-v1.architecture.md#8-首步-poc-验证清单与回退门禁)暂停并处理。

**一个需求主对话，按需复用执行对话**

主对话负责接口、依赖、任务分配、集成、提交与交付。前端、后端、数据处理、AI 功能和联调自测是同一构建团队内的执行对话。只在获准开工且有任务时使用。每批固定一个主对话，另用 3–5 个执行对话。最多涉及 **6 个对话，同时执行最多 5 路**。主对话在并行开发期间等待交付，不占第六路。独立验收、评审和发布不在此列。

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

本 PR 仅新增本文件 `plans/bid-workbench-v1.plan.md` 和 [技术架构](bid-workbench-v1.architecture.md)（`plans/bid-workbench-v1.architecture.md`）。基线为 [意图](../intent/bid-workbench-v1.md)、[获批规格](../specs/bid-workbench-v1.spec.md) 与 [交互原型](../specs/prototypes/bid-workbench-v1/index.html)。一期权限按规格 §10 的第 7、10 项执行，同组织内部成员共用，跨组织始终隔离。

<details>
<summary>展开按四层和批次分组的实施文件清单</summary>

下列均为实现阶段相对仓库根目录的拟用路径，按首次引入批次列出，后续同职责修改复用原文件。`AGENTS.md` 更新命令和架构摘要，`.env.example` 只列变量名。技能按编排用例挂载，独立存放。目录与准入规则见[四层职责](bid-workbench-v1.architecture.md#1-系统总览与目录分层)。

- **工程与门禁配置**：
  - M0 `apps/api/main.py`、`AGENTS.md`、`compose.yaml`、`.env.example`、`scripts/dev/test-app.sh`、`scripts/dev/lint-app.sh`、`scripts/dev/build-app.sh`、`scripts/dev/measure.sh`、`scripts/dev/check_dependencies.py`、`scripts/dev/check_limits.py`、`apps/web/Dockerfile`、`apps/web/package.json`、`apps/web/pnpm-lock.yaml`、`apps/web/pnpm-workspace.yaml`、`apps/web/tsconfig.json`、`apps/web/eslint.config.mjs`、`apps/web/prettier.config.mjs`、`apps/web/harness.lock`、`apps/web/cordis.patch.yml`、`apps/api/Dockerfile`、`apps/api/pyproject.toml`、`apps/api/uv.lock`、`apps/contracts/openapi.json`、`apps/web/playwright.config.ts`
  - M0 本地隔离容量实验专用 `scripts/dev/m0/Dockerfile`、`scripts/dev/m0/runtime.py`（离线装配与前置核验）、`scripts/dev/m0/gateway.py`（受保护的同源预览）、`scripts/dev/m0/browser.mjs`（macOS 沙箱浏览器驱动与交互计时）、`scripts/dev/m0/client_metrics.py`（仅采集本轮浏览器与 Node 驱动开销）、`scripts/dev/m0/host_client.py`（校准跨进程时钟、汇总客户端指标）、`scripts/dev/m0/ocr.py`、`scripts/dev/m0/documents.py`（同样本候选对照及串行扫描、转换、恢复）、`scripts/dev/m0/run.py`（驱动本机客户端，对齐任务时序并汇总服务与客户端采样）、`scripts/dev/m0/sampling.py`（按项目批量采集，分别报告同窗用量、生命周期峰值和后台负载）。限 P1、P2 通过后的本机独占试验，不提前实现 M1、M2 业务。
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
  - M0 `tests/conftest.py`、`tests/test_poc.py`、`tests/test_guard.py`、`tests/test_contracts.py`、`tests/test_boundaries.py`、`tests/e2e/poc.spec.ts`、`tests/test_capacity.py`（服务帧内同步客户端采样）、`tests/test_sampling.py`（离线验证错峰、容器去重和缺测处理）、`tests/test_anchors.py`（验证会话到期、版本及阶段授权边界）、`tests/unit/anchor.test.ts`（验证页内行框边界和高亮坐标换算）、`tests/test_host_client.py`（离线核对双用户隔离、时间重叠、服务去重、客户端归属与缺测拒绝）、`tests/unit/host-client.macos.test.ts`（macOS 专项，拦截浏览器启动，核对真实驱动的校时、保活、错序和断管）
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

**任务边界与交付**

| 对话 | 独占修改范围 | 交付条件 |
| --- | --- | --- |
| 需求主对话 | `apps/contracts/`、生成的 `apps/web/src/adapters/apiTypes.ts`、项目启动入口、依赖与锁文件、工程配置、文档及公共脚本 | 发出基线、接口版本、分工清单与脱敏样例，集中集成、运行门禁并交付同一版本 |
| 前端 | `apps/web/src/` 页面、前端编排、视图状态和适配，排除主对话维护的 `index.ts` 和生成类型。负责 `cordis.patch.yml` | 空、加载、错误、成功四态可复现，接真实接口后核对主题、风险文字及原型截图 |
| 后端 | `apps/api/routers/`、`services/`、`domain/`、认证和存储客户端，排除下列技能编排文件。M0 独占预览适配和文档容器 | 台账、权限、事务、状态机与定点计算有单测，接口与契约一致 |
| 数据处理 | `db/`、`apps/api/repositories/`、`apps/api/clients/documents/` 和 `embeddings.py`，从 M1 起接管文档适配 | 空库与升级可复跑，组织隔离、文档锚点、索引和成品清单可核验 |
| AI 功能 | `bidding-skills/`、`apps/api/services/skills.py`、`apps/api/clients/deepseek.py` 和 `offline.py` | 技能有阶段限定、最小脱敏输入、离线结果和拒绝用例。仅通过后端外发接口调用 |
| 联调自测 | `tests/e2e/`、`tests/conftest.py`、`scripts/dev/measure.sh` 及下述跨模块测试 | 固定样本和预期，汇合后对真实本地服务跑回归，提交复现步骤、脱敏证据和修后结果 |

主对话保管 `apps/api/main.py`、`apps/web/src/index.ts`、构建配置和公共脚本，表内指定专属脚本除外。`tests/` 下的 Python 测试按文件划分。联调自测负责 `test_poc.py`、`test_guard.py`、`test_contracts.py`、`test_boundaries.py`、`test_capacity.py`、`test_performance.py`。数据处理负责 `test_rls.py`、`test_ocr.py`、`test_retrieval.py`、`test_anchors.py`、`test_render.py`。AI 功能负责 `test_outbound.py`、`test_offline.py`。其余领域和接口测试由后端负责。联调自测对话负责编排和核对 F7 全套断言，领域测试的修订仍由后端完成。

**每批如何联调**

1. **对齐输入和输出。** 主对话先列验收用例，在 `apps/contracts/openapi.json` 冻结请求、响应、状态、错误和脱敏样例。执行对话只读同一契约。接口变化先暂停有关任务，由主对话同步样例与生成类型，再放行依赖方。
2. **并行实现。** 每批给出允许修改的具体路径和明确的交付条件。各对话先写失败测试或验收样例，再实现分配内容。一个文件同一时间只交给一个对话。遇到共享文件由主对话收集变更并串行修改，移交前先核对未提交差异。执行对话不得自行合并或推送。
3. **按依赖汇合。** 主对话接收文件差异、契约版本、测试输出与未通过项，逐项核对归属。依次集成数据库与文件适配、后端规则与接口、可用的受控技能、页面和回归用例。每批从已合入的上批版本升级，使用本批迁移验证空库和升级库，完成构建再交联调。
4. **真实联调。** 前端停用模拟接口，接通本地 API、数据库、私桶和任务队列。模型走明确标注的离线模式。先走正常路径，再验证拒绝访问、旧版本冲突和失败重试。改价在 M4 核对界面与数据库，M5 对照四张表和人民币大写，M6、M7 再查待复核与旧定稿失效。
5. **修复与交接。** 失败用例回到原文件责任对话，由联调自测先复测再回归。主对话核对接口与实现，整理 F 编号、提交号、脱敏证据和剩余风险。独立验收和评审收到同一候选版本，提出问题则退回本地修复并重交。批次验收、评审与负责人合并完成后再进下一批。

每个里程碑单独开一个 PR。用独立 worktree，从最新 `origin/main` 建 `feat/bid-workbench-v1`。上一里程碑获批合并并清理旧 worktree 后，基于更新后的 main 重建同名分支，序号只写在 PR 标题中。每批先写验收测试，再实现并跑全量回归。数据库迁移随声明式 Schema 提交，同批验证空库与上一版本升级。偏离计划同提交更新本文，架构变化同 PR 更新架构文档并说明理由。代码合并后经后续 PR 将架构摘要补入 `AGENTS.md`「目录与架构」，全文保持一页。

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
4. **完成标志与命令**：`make lint && make test && make build` 通过。未登录只能访问登录和健康检查。同组织可共享，另一组织无法读取项目、文件或任务。M2 建索引后补测向量隔离。手点、直达 URL、助手都不能越级。刷新、取消、重启再试只生成一次业务结果。后续每次加表和路由都扩充同一套隔离用例。

### M2 · 企业知识库与历史投标书冷启动（预估：4.7–10 小时）

共用上传校验、锚点解析和本机 OCR。P2 按企业信息与证照、资质与检测报告、业绩合同、供应商与产品参数、公共方案与模板分组。低于 85% 的字段标黄，左原件右字段复核，确认才进有效索引。证书默认提前 60 天提示，合同核对盖章、签订日期与供货范围页。P3 实现历史上传、双来源与投标结果筛选、统计、改标记、预览与删除。按章清洗旧甲方、旧项目名与编号、报价、日期，验证后才可检索。P5 先接开放参数与知识库重算。

1. 先写能复现证书到期边界、缺页与历史内容清洗的失败测试，再实现领域规则。
2. 后端按契约接入本机解析、资料版本、清洗和检索，同步限定可召回状态，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。复核扫描件，更新资料并查历史块。
4. **完成标志与命令**：`make lint && make test && make build` 通过。84.99% 与 85% 分界明确，证书过期、临期、缺页可追溯。覆盖、更新和删除须二次确认、写审计，旧索引失效并切走已删详情。历史原件和可复用块分离，清洗存疑的块不能进入召回结果。

### M3 · 新建、选包、拆解和阶段 1 确认（预估：5.2–11 小时）

上传置顶，元数据选填。解析后人工选一个包，保留公共条款，硬扫星号、否决词、金额日期及表格。分章抽取只补候选，按包、来源锚点与约束去重。落项目卡、红线、评分、资格、供货参数和第六章官方范本六张底表。P4 按原型 12 板块展示，点击章/条/页定位高亮。补遗按原版本增量比较，保留差异和旧锚点，重开受影响确认，联动下游。

1. 先写能复现跨包污染、低置信度误确认和重复补遗的失败测试，再实现领域规则。
2. 后端按契约接入任务到选包的检查点、六表、锚点与确认历史，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。在预览中定位原文，更正字段，刷新核对更正、原件与审计。
4. **完成标志与命令**：`make lint && make test && make build` 通过。两包数据隔离，原型第二包限价 165 万、报价 148 万仅作交互回归。批量确认限非关键且置信度 ≥85% 的项，红项和低置信度项逐条核对。重复导入同一补遗不重复建条款，过期任务不覆盖新版本。

### M4 · 阶段 2 排雷、报价与四选一（预估：5.6–11.8 小时）

先用配套样本写「证明」中 F7 表的断言。按废标红线、资格与资质、评分项、技术参数、报价与零整比五组左右对照，规则先算，按组织向量与关键词召回，只有红黄缺口可请求解释。网页和 CSV/XLSX/XLS 共用字段、单位和精度校验，显示行级错误与变更预览，确认后整批入库。补素材后重算，查历史可选清洗块，暂不响应至少 8 字理由并转终审，人工说明只作记录。对价格和取舍逐项留痕。P5 保存参数后按版本重算知识库和进行中项目。

1. 先写能复现资格与业绩重复计分、超限和人工说明误放行的失败测试，再实现领域规则。
2. 后端按契约接入资料与条款匹配、定价、导入事务和审计，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。先改一笔单价，再导入一份含错行的表格。
4. **完成标志与命令**：`make lint && make test && make build` 通过。离线断言全部通过，绿项零请求。说明或复用历史后红项仍在。超限、规则重算结果变化或上游补件触发相应复核，报价与后续表格同源。重算失败可重试，旧结果不得当作新结果用于定稿。

### M5 · 阶段 3–4 锁定大纲与人工正文（预估：5–10.8 小时）

锁定第六章一级目录。二三级节点可增删、改名、调序、绑定材料及评分项。按去重后的评分项集合计算覆盖，缺项可定位。文字章只取已确认引用与清洗通过的历史块 Top-3，建议流入独立草稿区，人工逐段追加或二次确认覆盖。缺数据写黄色 `【待补充：说明】` 并支持清单跳转。官方范本按字段套打，四种表格由后端渲染。每次保存创建新版本，回滚复制旧内容为新版本，重新逐章确认。

1. 先写能复现重复覆盖、并发写入和金额漂移的失败测试，再实现领域规则。
2. 后端按契约接入大纲、模板、章节、快照和模型建议的隔离写入，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。删章、恢复旧版，核对正文与助手建议互不覆盖。
4. **完成标志与命令**：`make lint && make test && make build` 通过。漏一评分项、缺必答章或空标题均挡住阶段 4。晚到的建议不覆盖手改正文。并发保存报告冲突，回滚保留旧版并标黄下游。改数量或单价后，表格、大写与总价一致，缺值不能猜填。

### M6 · 阶段 5 排版与逐字复验（预估：5.2–11.2 小时）

冻结已确认的章节、确定性表格和附件版本。按架构 §5 拼装 DOCX，提供页面、字体、行距、签章位与 A4 三区预览。样式建议只能更改版式。重新抽取成品文本，与阶段 4 基线逐段比对并展示差异位置。草稿二次确认后导出，逐页加「草稿-仅供内部核对」水印。

1. 先写能复现漏字、漏附件与段落换序的失败测试，再实现领域规则。
2. 后端按契约接入冻结版本、拼装、复验、转换队列和证明存储，验证失败路径和重试。
3. 前端按原型实现四态，接真实本地接口联调。切换版式并点开差异，检查预览和附件顺序。
4. **完成标志与命令**：`make lint && make test && make build` 通过。仅换版式正文零差异，篡改一字、调换段序、漏一个表格单元格或缺附件均拦截并定位。改排版参数触发阶段 6 待复核，转换失败可从检查点续跑。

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

依据 `team-coding-standards` 强制项。从 M0 起接通现有 CI 的 `make lint` 和 `make test`。由 `scripts/dev/` 在锁定依赖的环境内执行，无需改受保护工作流。工具缺失、检查失败或业务测试未运行均返回失败。主对话在每次提 PR 前逐条自查并附结果，独立评审按条款复核，违规先修再合。

| 检查 | 必须满足 |
| --- | --- |
| Python | Ruff 格式检查、静态检查、导入排序和圈复杂度，mypy 严格类型检查。核心模块及公开接口完整标注类型 |
| TypeScript | Prettier 格式检查，ESLint 检查导入顺序、圈复杂度、嵌套和新增 `any`，TypeScript 开 `strict` 并运行 `tsc --noEmit` |
| 结构与体量 | `check_dependencies.py` 和前端导入规则拒绝跨层反向引用与环。`check_limits.py` 检查文件 ≤300 行（仅纯类型定义或生成文件例外）、函数 ≤50 行、条件嵌套 ≤3 层。两种语言的圈复杂度项目初值建议 ≤10，超限按职责拆分 |
| 业务与接口 | `test_boundaries.py` 覆盖禁止依赖，`test_contracts.py` 核对 OpenAPI、生成类型、错误结构与样例一致。金额、费率、税率、评分使用 Decimal 或最小整数单位，覆盖零值、等于上限、刚超限、临期前后及无效输入。核心规则不连数据库或网络即可单测 |
| 人工复核 | 按架构 §1 检查命名、注释、异常、脱敏及单一职责。禁止用忽略指令隐藏问题。确有必要须同行说明理由并经评审确认，项目例外在 `AGENTS.md` 说明。不得跳过、删改原测试使结果转绿 |

- **本次规划**。运行 `git diff --check`、`make lint`、`make test`、`make build` 以及 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch plan/bid-workbench-v1`。两份修订稿均为待审批，待项目负责人明确确认本次修订，再按届时生效的仓库门禁办理状态更新。本批只验证文档、制品链与现有治理测试。
- **实施各批**。本地 `docker compose up -d`，运行 `make lint`、`make test`、`make build` 和 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch feat/bid-workbench-v1`。M0 起用 `scripts/dev/measure.sh` 保存脱敏测量结果，M7 用 `scripts/dev/demo.sh` 复演无密钥全流程。业务测试入口必须实际运行已落地的测试，失败不得跳过。PR 原样附验证输出，标注未通过项与偏离。
