# Architecture: 智能标书工作台第一版（源自 specs/bid-workbench-v1.spec.md，main@60e0382）
作者：S3-构建工程师（只读规划模式产出）｜审批：项目负责人｜状态：草稿

依据 [规格 §6–§10](../specs/bid-workbench-v1.spec.md) 和 [实现计划](bid-workbench-v1.plan.md)。本稿说明拟实施的设计。版本候选、资源余量与性能目标均待 M0 及后续里程碑验证。

## 1. 系统总览与职责

一个项目只处理一个标包。用户在同一个网页工作区核对来源、作出选择并导出文件。AI 提供候选和草稿，确定性服务负责计算与门禁，人工确认产生可追溯的版本。

```mermaid
flowchart TB
    U["内部成员 · 浏览器"] --> W["HTTPS 入口与会话校验"]
    W --> UI["DSH Web UI<br/>项目、知识库、历史、设置"]
    W --> API["FastAPI · 身份与组织校验"]
    UI --> G["单一助手 · 技能白名单"]
    G --> API
    API --> S["状态机 · 规则、版本与审计"]
    API --> A["Supabase Auth"]
    S --> DB[("PostgreSQL · RLS 与 pgvector")]
    S --> J["持久任务 · 限流与重试"]
    J --> D["本机解析与 OCR<br/>拼装与转 PDF"]
    D --> B[("私有 Storage · 原件与定稿")]
    J --> S
    API --> B
    S --> R["按用途取字段、脱敏、记账"]
    R --> O["离线演练 · 本地结果"]
    R --> L["DeepSeek API"]
```

| 边界 | 职责及限制 |
| --- | --- |
| 浏览器与 DSH 插件 | 只展示授权视图。统一侧栏承载三项主导航、项目切换、六阶段与七组产物（招标资料、解析、匹配、大纲、章节、排版、审查与导出），底部为主题、设置、账号与退出。右侧助手支持对话与任务。预览按锚点申请带水印页面 |
| FastAPI 应用层 | 从有效会话解析组织、成员与角色。页面、工具、异步执行均走同一个动作校验器。拒绝客户端指定组织、代签确认、修改规则结论或直接写数据库。仅人工入口可选包、裁决、采纳、确认、豁免、导出 |
| 领域层 | 管理阶段、条款依赖、规则版本、材料引用、价格、正文、排版证明和终审快照。规则先算，检索只补候选，模型不能改变事实字段和判断 |
| 任务与文档层 | 在自有环境按任务读取限定对象。解析、OCR、清洗、检索索引、套打与 PDF 转换各自保存检查点。业务结果回交应用层校验版本后写入，文档进程不能直接定稿 |
| 数据层 | Supabase Auth、PostgreSQL、pgvector、私有 Storage。交易数据和审计成对提交，原件、预览、草稿、定稿分开授权。浏览器和模型均不持有服务密钥 |

## 2. 技术栈与版本

规格 §7 选定方案 A。下列候选用于复现首轮验证，不能据此宣称已兼容。合入实现时以提交号、依赖锁和镜像摘要为准，变更需重跑 M0 对应用例并在同一 PR 更新本表。

| 组件 | 拟用基线与锁定方式 | 验证责任 |
| --- | --- | --- |
| DeepSeek Harness Web UI | 首轮候选 [dsh-v0.4.1-alpha.1](https://github.com/deepseek-ai/deepseek-harness/commit/c66d0951286d8351e85186dc50d660ae2703ba4c)，锁 `c66d0951286d8351e85186dc50d660ae2703ba4c`。按[该提交清单](https://github.com/deepseek-ai/deepseek-harness/blob/c66d0951286d8351e85186dc50d660ae2703ba4c/package.json) 选 Node.js 24.22.3、pnpm 11.28.5，记录于 `harness.lock`、`pnpm-lock.yaml` | 这是预发布候选。M0 检查插件打包、预览、工具裁剪、版本锁与许可证清单，禁止跟随浮动分支 |
| 独立业务 API | Python 3.12，FastAPI，精确补丁版本与传递依赖写 `uv.lock` | 与仓库 CI 的 Python 主次版本一致。M0 验证最小服务与离线测试 |
| 解析、OCR 和导出 | PyMuPDF、pdfplumber、DOCX XML、python-docx、docxtpl、PaddleOCR 或 RapidOCR、LibreOffice Headless 和中文字体包 | M0 相同样本比对 OCR 字段准确率、峰值和耗时，选择一套本机引擎。锁 Python 包、模型校验值、字体和转换镜像，M6 再验分页与字符一致性 |
| 数据与检索 | Supabase Auth / PostgreSQL / Storage，pgvector，声明式 SQL。向量按规格 `vector(1536)` | 规格未指定发行号。M0 记录配套镜像摘要与数据库、扩展版本。拟在本机生成 1536 维向量，核验维数、资源和召回，不增加外部嵌入服务 |
| 模型与演练 | DeepSeek API，模型标识由服务端配置。离线用本地脱敏样本和规则结果 | 上线前记录实际模型标识及技能版本。无密钥或手动离线时禁止模型出站，不能伪造在线成功记录 |
| 运行与验收 | Docker Compose，浏览器端采用 Playwright，后端采用 pytest | M0 记录工具、浏览器和基础镜像版本。每批使用同一锁定环境验证 |

## 3. 数据模型、表结构与权限隔离

### 表与约束

业务主键默认 `bigint generated always as identity`，用户主键匹配 Auth 的 UUID。每张业务表都有非空 `org_id`，组织根表以自身 `id` 定义边界，提供等值 `org_id` 列。时间采用 `timestamptz`，业务日按中国标准时间判定，枚举用 `text` 与 CHECK。下表省略公共主键、组织键与时间列，括号内为关键列。

| 范围 | 表、关键字段与不变量 |
| --- | --- |
| 组织与成员 | `organizations(name)`，`user_profiles(id→auth.users, role, display_name_alias, active)`。角色限定 specialist、supervisor、admin。成员不可自改组织、角色或启停状态 |
| 项目与阶段 | `projects(owner_user_id, title, tender_code, selected_package_name, max_bid_limit_wan, bid_deadline, current_stage, status, revision, is_historical_archive)`，`project_stage_states(project_id, stage_no, state, confirmed_by, confirmed_at, input_revision)`。每项目六行，阶段号 1–6 唯一，第 0 步用任务表示 |
| 持久任务 | `async_jobs(project_id, actor_id, job_type, status, progress_pct, current_step, checkpoint_json, input_revision, request_id, lease_until, error_message)`。允许知识库任务无项目，按组织、任务类型和请求标识去重。检查点仅存对象引用、游标和版本 |
| 文件、条款与范本 | `tender_documents(project_id, doc_kind, storage_path, file_hash, page_count, ocr_confidence, revision)`，类型 primary_tender / addendum。`tender_clauses(doc_id, package_ref, section_group, chapter, clause_no, page_no, anchor, is_star_clause, confidence, requirement_text, structured_constraint, source_type, confirmed)`。`tender_official_templates(doc_id, template_code, template_name, storage_path, field_schema)` |
| 企业知识库 | `kb_nodes(parent_id, category_tab, title, wiki_markdown)` 五类树，`kb_assets(node_id, asset_type, title, storage_path, structured_meta, ocr_review_status, version)`。新版本保留历史绑定，旧版停止新召回，删除或失效触发在编项目复核 |
| 历史与向量 | `history_bids(project_id, source_kind, bid_outcome, title, bid_code, submitted_at, storage_path, reusable_blocks, sanitized_legacy_entities)`，来源 system_archive / local_upload，结果 won / submitted / lost。`knowledge_embeddings(source_type, source_id, source_version, chunk_index, content_excerpt, embedding)`，只存清洗后的可复用片段，按来源版本和块序号去重 |
| 匹配与定价 | `clause_matches(project_id, clause_id, matched_asset_ids, risk_level, decision_source, rule_code, rule_version, reasoning_chain, human_action, human_reason, confirmed_by, confirmed_at)` 记录依据与裁决两条线。`bid_pricing_items(project_id, item_name, qty, unit_price_wan, subtotal_wan, is_spare_part_group, revision)` 统一供排雷、套表和终审使用 |
| 章节与排版 | `bid_sections(project_id, parent_id, sort_order, title, is_mandatory, render_mode, mapped_scoring_ids, bound_asset_ids, human_content, ai_draft_content, placeholder_count, content_sha256, confirmed, version)` 分叙述、确定性表格、官方范本。`bid_section_versions(section_id, version, human_content, content_sha256, saved_by)` 每章版本唯一。`layout_configs(project_id, page_settings, input_revision, last_diff_chars, last_diff_verified_at)` |
| 终审与不可变导出 | `review_decisions(project_id, reviewer_id, decision, waived_clause_ids, issue_refs, reason, input_revision, snapshot_export_path)` 逐项追加，豁免理由去空白后至少 8 字。拟补 `export_snapshots(project_id, request_id, input_revision, manifest, created_by)`，清单含决策引用、版本、格式、文件路径与校验值，记录一经发布不再修改 |
| 设置与台账 | `rule_configs(version, cert_warn_days, star_symbols, limit_warn_pct, required_pages)`，另设组织级 `engine_settings(offline_enabled)`。`audit_logs(actor_id, action, target_type, target_id, request_id, result)`，`llm_outbound_logs(actor_id, project_id, skill_name, doc_id, segment_ref, request_id, redacted, status, latency_ms)` 只追加，发起与结果以同一请求标识关联 |

六张底表是**同一版数据的六个查询视图**。项目元数据来自 `projects`。红线、评分、资格、供货与参数分别来自按类型筛选的 `tender_clauses` 和结构化约束。第六章范本来自 `tender_official_templates`。同一条款可被多个视图引用，同一事实只改一处。章、条、页、坐标或 XML 节点、文档版本与包号组成锚点。DOCX 先保留节点路径，再用锁定的字体和渲染器映射预览页，定位不唯一时提示人工核对。

### RLS 与文件隔离

1. 除 `/login`、`/health` 外，页面、插件、API、流式连接和下载一律验证会话及有效成员，未登录返回 401，网页跳回登录。关闭公开注册。每次写入、任务领取和发布前复核成员状态。
2. 所有业务表启用 RLS，策略限定 `authenticated`，用 `(select auth.uid())` 取当前成员组织。读用 USING，写同时检查 WITH CHECK。需要避免成员表递归时使用 `private` 下最小权限函数，固定空 `search_path`，回收公共执行权，只授予策略需要的权限。组织内共享，`owner_user_id` 与 `role` 先用于留痕和二期收紧。
3. API 从会话取组织，查询显式带 `org_id`。跨表用组织与对象的复合外键，项目子项再校验项目归属。数组、JSON 引用与多态来源写入前逐项校验同组织及有效版本。面向用户的视图和检索沿用调用者权限。普通账号禁止直写状态、审计、豁免与定稿。后台任务只拿本次任务授权的对象，不能把高权限凭据传给插件。
4. 私桶按 `orgs/{org_id}/` 加随机对象键存放，存储策略与业务记录双检。授权后由服务端取最长 5 分钟的签名访问权，原文核对走账户别名水印预览，禁止公开桶、跨组织链接和日志记录签名参数。停用后不能再申请或经代理访问。
5. 外键及 RLS 列建 B-tree，常用复合索引为 `(org_id,status,bid_deadline)`、`(org_id,project_id,risk_level)`、`(org_id,created_at desc)`。资产元数据用 GIN `jsonb_path_ops`，向量用 HNSW `vector_cosine_ops`。先按组织、来源、版本及清洗状态限定候选，再合并关键词与向量排名并去重。回归同时检查召回率及另一组织返回 403 或空集。

## 4. 模块间接口、外部服务与外发范围

### 应用接口

下表为拟定的同源接口，项目路径前缀 `/api/projects/{id}` 简写为 `P`。每个修改请求带唯一请求标识，已有对象带期望版本。成功回传新版本及受影响阶段，长任务返回 202 与任务标识，版本冲突返回 409 并提示刷新，越权返回 403 或空集，参数错误仅给出位置和中文修正办法。界面不显示异常栈。

| 调用 | 输入与返回 | 服务端约束 |
| --- | --- | --- |
| `POST /login`、`POST /api/logout`、`GET /api/projects` | 会话、项目过滤与进度摘要 | 受控建号，组织来自有效成员。退出销毁会话 |
| `POST /api/projects`、`POST P/package`、`POST P/addenda` | 招标文件与选填元数据 → 项目和任务。包号 → 拆解任务。补遗 → 差异与受影响条款 | 一项目一包。文档按项目、类型与内容摘要去重。选包限人工，补遗仅在开标前进入在编版本 |
| `GET P/tables`、`GET P/preview`、`POST P/clauses/confirm` | 版本、锚点、条款集合 → 六表、带水印页面或已确认与跳过清单 | 只接受有效来源。批量过滤所有关键或低置信度项，逐条操作写入操作者与时间 |
| `POST /api/kb/assets`、`POST /api/history-bids`、`POST P/archive` | 资料、新版本、成品或归档方式 → 资产、历史记录或清洗任务 | 版本覆盖、删改与归档二次确认，中止不沉淀。清洗与索引成功后才能复用 |
| `POST P/matches/recompute`、`POST P/pricing/import`、`POST P/decisions` | 生效规则、报价参数、证据、取舍与理由 → 分项结果、依据、风险与遗留 | 先校验整批再写入。报价由人确认，人工说明不能改变规则颜色 |
| `PUT P/outline`、`PUT P/sections/{sid}`、`POST P/sections/{sid}/restore` | 目录、引用、正文或旧版本 → 覆盖缺口、占位符、快照与版本 | 拒绝修改法定一级目录和确定性表格。新版本与阶段联动在同一事务提交 |
| `POST P/stages/{n}/confirm`、`POST P/layout`、`POST P/review`、`POST P/exports` | 当前版本、排版配置、人工决定与格式 → 状态、证明、问题或导出任务 | 阶段 6 确认只随定稿成功提交。人工二次确认绑定具体对象、动作和版本，重放请求返回原结果 |
| `POST P/assistant`、`GET /api/jobs/{id}`、`POST /api/jobs/{id}/retry`、`POST /api/jobs/{id}/cancel` | 阶段、技能、引用 → 建议流或任务进度与检查点 | 任务归属及阶段重验，断线可续读。取消后丢弃迟到结果 |
| `PUT /api/settings/rules`、`PUT /api/settings/offline`、`GET /api/settings/records` | 参数、离线开关、分类筛选 → 规则版本、重算任务、只读状态或台账 | 仅四类规则参数可调，配置及切换均有审计。后台任务在独立页签查看 |

### 对话与七项技能

`skill-filesystem` 只读加载 `bidding-skills/<name>/SKILL.md` 中当前阶段需要的技能。`skill-office` 仅在通过裁剪验证后处理授权对象。网页与助手共享状态机，助手无确认、豁免或导出工具。所有回复标注「AI 建议，请以原文和规则校验为准」，引用不足则提示核对。

| 阶段 | 技能 | 允许的最小输入 → 结果 |
| --- | --- | --- |
| 0、1 | `tender-clause-extract` | 单章去标识化的约束字段、类别和锚点代号 → 条款候选与置信度 |
| 2 | `gap-remediation-advisor` | 红黄缺口类型、缺失字段和规则编号 → 补救建议 |
| 2 | `deviation-table-draft` | 红黄偏离项和已确认的差异字段 → 偏离文字建议，数值列由代码填充 |
| 3 | `outline-planner` | 脱敏标题、评分项与材料代号 → 二三级目录映射候选 |
| 4 | `section-draft-writer` | 仅本章所需的脱敏约束、评分点、材料事实、最多三个已清洗历史块的必要信息与模板槽位 → 建议草稿 |
| 4、6 | `consistency-and-placeholder-scan` | 本地检查后的冲突类别、缺失字段与位置代号 → 核对提示 |
| 6 | `supervisor-review-brief` | 五检结果的脱敏结构化摘要 → 一页简报。放行结论仍由规则和人决定 |

- **模型出站**。对话、技能和可选的阶段 5 样式建议都经过唯一服务端出口。文件、用户粘贴和工具结果视为不可信数据。按用途重建允许字段，移除姓名、联系方式、证件号、真实客户、项目标识及无关报价。禁止发送原文正文、原图、完整提示历史、文件链接或凭据。无法安全提炼时仅保留本地规则结果并提示人工录入。
- **工具与模型分开校验**。`cordis.patch.yml` 禁用宿主 shell、terminal、任意文件读写、`plugin_manager` 和 `computer-use`，移除 `ui-sidebar-terminal`、`ui-plugin-market` 与插件管理入口。`ctx.tools.guard()` 校验工具、阶段、作用域和输入，`tools/post-execute`、`tools/result` 过滤返回和追加记录。工具钩子不能代替请求发出前的脱敏和记账。模型输出按字段、类型与来源校验，拒绝未知引用。
- **台账与离线**。出站前先追加时间、组织、操作者代号、用途、项目/文件/段落代号和脱敏状态，失败则禁止发送。结束追加状态和延时，不记录正文。无密钥、选择离线或服务不可用时保留本地确定性功能。演示只展示明确标注的样本结果，真实项目缺信息保持待补充。离线开关不能在缺密钥时强制联网。
- **其他服务**。Supabase 承担认证、私有文件与结构化数据。本机 OCR、嵌入、Office 转换无公网外发。外部电子招投标平台无接口、无账号托管，人工下载后自行交标。

## 5. 关键流程与一致性

### 上传、选包与增量复核

```mermaid
sequenceDiagram
    actor U as 内部成员
    participant A as 应用与状态机
    participant Q as 任务和私有存储
    participant D as 本机文档服务
    participant G as 受控建议服务
    U->>A: 上传招标文件或补遗
    A->>A: 校验会话、文件和项目版本
    A->>Q: 保存私有对象与待处理任务
    A-->>U: 返回任务标识与进度入口
    Q->>D: 解析页码、坐标、节点和表格
    opt 纯图页或图片
        D->>D: 本机 OCR 并标记低置信度字段
    end
    D-->>A: 返回锚点和候选包
    alt 多包且尚未选包
        A-->>U: 暂停在选包检查点
        U->>A: 确认唯一标包
    else 补遗
        A->>A: 只匹配已选包和公共条款的增量
    end
    A->>D: 切章并硬扫星号、否决词和表格
    D-->>A: 规则事实与第六章范本
    A->>G: 最小字段提取或离线演练
    G-->>A: 带来源的候选项
    A->>A: 核对输入版本、归并去重、更新六表与审计
    A-->>U: 高亮来源、变动项与需逐条确认项
```

- 主文件、补遗与成品历史限 PDF/DOCX ≤50 MB，知识库另收 PNG/JPG/JPEG ≤20 MB，报价模板限 CSV/XLSX/XLS ≤20 MB。检查扩展名、大小、MIME、适用的魔数与内部结构，CSV 验编码、表头和列类型。仅取数据值，不执行宏、公式、链接或内嵌指令。未知格式和压缩展开超限的文件不进入处理队列。
- OCR 置信度取 0–1，条款置信度取 0–100，统一换算后比较 85% 门槛。缺置信度视为待核对。底表按项目和版本一次切换。补遗只替换新增、删除和变化的条款，保留旧版本及确认历史。取消、冲突或无法匹配时保留上一版，待核对差异未处理前不能沿用旧确认定稿。

### 阶段转换与确定性规则

```mermaid
stateDiagram-v2
    [*] --> locked
    locked --> not_started: 拆解及前置就绪
    not_started --> in_progress: 人工开始
    in_progress --> confirmed: 人工确认
    confirmed --> in_progress: 修改
    confirmed --> needs_review: 上游发生实质变更
    in_progress --> needs_review: 上游发生实质变更
    needs_review --> in_progress: 前置通过后复核
    not_started --> locked: 前置确认失效
```

状态与访问权分开检查。每次操作锁定项目版本并核对阶段 1 至当前阶段之前均为 `confirmed`。本阶段修改重开本阶段，所有已开始或已确认的下游变为 `needs_review`，未开始的下游锁定。允许定位到最早可整改的位置，未满足前置时不得执行后续业务操作。重新确认逐级推进，旧确认、旧终检和旧豁免仅供追溯。阶段 6 的完成转换与快照发布同事务提交。

| 阶段 | 人工确认的前提与结果 |
| --- | --- |
| 1 解读 | 12 板块按原型导航，展示判断来源、置信度、风险、章/条/页和高亮。未核对关键项或低置信度项不得通过。确认条款只表示读懂要求，材料风险仍由阶段 2 计算 |
| 2 匹配 | 先算规则，再混合召回，仅请模型解释红黄缺口。材料、报价与缺口处理均有人确认。补件须重算变绿才闭环，查历史或人工说明保留原色。暂不响应理由至少 8 字并在终审复核 |
| 3 大纲 | 第六章一级目录锁定。已映射有效评分项的去重集合等于应覆盖集合，必答章节齐全，空标题为零，删除二次确认。无评分项时核对来源，禁止把抽取失败当成全覆盖 |
| 4 填充 | 人工选择追加或二次确认覆盖。草稿与正文分字段、分写入口。保存自动快照，回滚产生新版本。逐章确认，固化有序正文和表格基线，残留占位符进入终审清单 |
| 5 排版 | 附件、模板、签章框、目录与字体检查通过，正文逐段内容、顺序和表格单元格一致，新增与删除字符数均为零，保存可展开证明 |
| 6 终审 | 当前版本通过五类扫描并完成人工处置。导出须勾选 DOCX、PDF 至少一项，红项逐项处理并履行二次确认，生成成功后返回快照 |

**规则与金额**。默认临期 60 天（1–730），星号符号取 `*`、`★`、`▲`，限价临近提醒默认 95%（原型 50%–100%），合同关键页默认盖章、签订日期和供货范围。开放参数不能放宽招标文件硬约束。保存新规则版本后重算知识库及在编项目，按输入与结果变化标记待复核，定稿只读。证书以投标截止日核验，知识库独立按当日提示。业绩按有效合同去重，资格门槛内的合同不再加分。

数量 `numeric(12,2)`、万元单价 `numeric(14,4)`、万元小计与限价 `numeric(14,2)`。服务端使用 Decimal，接口以十进制字符串传递。按招标精度统一计算分项并求和，若输入会导致隐性舍入差异则提示核对后再确认。总价统一换算人民币大写，驱动《开标一览表》《分项报价表》《商务偏离表》《技术偏离表》及封面与终审。报价导入、人工更改、补遗限价变更均需刷新依赖。主样本有效报价数 ≤5 取全体均值，6–10 两端各剔一项，>10 两端各剔两项，基准价精确到万元小数点后六位。试算得分为 `35 − 0.5 × 偏差百分数`，限 25–45 分，保留两位。基准价及整机价不得用零作除数，假设试算单独标注，不能写回真实报价。

### 排版、终审与定稿

```mermaid
sequenceDiagram
    actor U as 内部成员
    participant S as 状态机和规则服务
    participant D as 文档服务
    participant B as 私有存储
    participant DB as 数据库
    U->>S: 确认阶段四并提交版式
    S->>DB: 冻结章节、价格、范本与附件版本
    S->>D: 只按冻结清单拼装
    D-->>S: DOCX、PDF 预览与文本证明
    alt 字符变化或附件不符
        S-->>U: 定位差异并阻止确认
    else 校验通过
        U->>S: 确认排版并请求终审
        S->>S: 执行五类终检并绑定输入版本
        S-->>U: 返回问题位置、整改入口与简报
        opt 未闭环红项
            U->>S: 逐项整改后重检或填写豁免理由并二次确认
            S->>DB: 追加版本化决定与审计
        end
        U->>S: 选格式并二次确认定稿
        S->>S: 复核前五阶段、终检版本与逐项处置
        S->>D: 有豁免时前置风险自查页
        D->>B: 写入仅内部可访问的候选文件
        D-->>S: 清单、文件校验值与复验证明
        S->>DB: 比较版本并原子提交快照、阶段六和审计
        alt 提交成功
            S-->>U: 授权下载选中的格式
        else 输入已变更或产物不齐
            S-->>U: 拒绝发布并提示复核
        end
    end
```

1. **拼装与复验**。封面与签章框 → 自动目录 → 官方套打表 → 按大纲顺序逐章放正文与确定性表格，每章后插入绑定的证书、检测报告、合同原件扫描页 → 样式注入 → 本机转 PDF。A4 预览分封面目录、正文表格、附件。草稿水印和定稿互相隔离。
2. **正文 0 字 Diff**。按章节、段落、表格行列稳定标识，从阶段 4 冻结内容构造基线，从生成文件独立重新抽取。合并样式造成的文本片段，统一换行表示，忽略可证明由排版生成的分页符。保留空格、数字、标点、段序、单元格与空段。只对明确标记的页码、目录、页眉页脚、水印、风险首页等生成区域单独校验，不能从文本任意删词。逐段 SHA-256 与字符差异均须匹配，断言 `added_chars = deleted_chars = 0`。核对附件引用、内容摘要与页序，PDF 另验中文字形、金额与可提取文本。抽取失败或不可验证即阻断。
3. **五类终检**。① 未闭环红项 ② 正文与表格剩余 `【待补充】` ③ 三大雷区 ④ 阶段 2 暂不响应遗留 ⑤ 0 字 Diff 复验。三大雷区分别检查全篇金额与大写、项目编号、招标人、工期及有效期同源一致，旧甲方与旧项目名残留为零，签章位齐备且公告日 ≤ 落款日 ≤ 开标日。结果携带规则编号、阶段、对象、锚点与处理状态，支持「打开位置」和整改后返回。
4. **放行与归档**。未闭环红项默认阻断。逐条豁免需满足理由长度、二次确认及永久审计，不能绕过前置确认、版本一致性和正文 Diff。存在有效豁免时所有选定格式首页附《未闭环风险自查提示页》，重排目录并复验。先写私有候选对象，再校验版本、文件清单与权限，最后以单个数据库事务发布快照。失败清理未引用候选，重试按请求标识复用结果。归档引用定稿快照，线下已投须明确确认并关联成品，中止项目仅移出活跃列表。删除历史条目不得级联删除定稿、决策或审计。

## 6. 部署架构

```mermaid
flowchart TB
    L["本地 Docker Compose<br/>脱敏样本、离线验收"] --> T["阿里云 HTTPS 预发<br/>容量、权限、备份恢复演练"]
    T --> H{"负责人授权发布"}
    H -->|通过| P["已有域名与 HTTPS 入口"]
    subgraph Host["阿里云自有服务器 · 私有网络"]
        P --> Web["DSH 与 FastAPI"]
        Web --> Data["Supabase 私有数据与存储"]
        Web --> Jobs["限流队列"]
        Jobs --> Docs["本机 OCR 与向量<br/>Office 转换"]
        Docs --> Data
        Web --> Out["模型出站控制"]
    end
    Out --> Model["DeepSeek API"]
```

- **本地**。按锁文件启动独立环境。无密钥跑双组织与六阶段回归，样本只读挂载。检查整条访问路径和中文字体。同一构建产物进入预发。
- **预发**。与生产分离账号、组织、私桶和数据库。为满足扫描原图不外发，本稿按自有服务器内的 Supabase 私有存储与数据服务估算容量，包含本地向量模型开销。若目标规格不足，先报告分项峰值与可选部署方式，不能把原图迁往未获批的外部服务。
- **生产交接**。S5 按批准后的部署流程执行，须项目负责人明确授权。仅 HTTPS 入口对外，TLS 1.2+，会话 Cookie 启用 `HttpOnly`、`Secure`、`SameSite=Lax`。数据库、存储与任务端口限私网。发布前备份数据库与对象清单，校验恢复后能按快照重新取件。异常先停新任务与导出，回退至兼容镜像并核对迁移和检查点。S3 不持有生产凭证，不执行生产发布。

## 7. 安全、日志与监控

| 关注点 | 采集及处理 |
| --- | --- |
| 凭据与输入 | 密钥只在服务端环境变量或受保护文件，DeepSeek 密钥不进入浏览器、仓库或演练。上传与解析按不可信数据处理。临时目录按组织和任务隔离，结束后清理。仅展示已授权水印原件 |
| 可追溯性 | 改数据的事务同步追加操作者代号、动作、对象、时间和结果。拒绝的操作以独立事件记录，不能随失败事务回滚消失。审计、豁免、外发记录只追加，禁普通角色更新、删除及级联清理。人工理由只保留在受限业务记录，不复制到日志 |
| 日志最小化 | 统一请求标识关联业务、任务和外发。白名单字段输出状态码、耗时、计数与定位代号。屏蔽原文、个人信息、真实客户、文件名、请求体、模型输出、签名链接和原始错误。设置页只读筛选，错误提示给中文原因与处理办法 |
| 任务可靠性 | `async_jobs` 通过事务领取和限时租约防重复执行，分步保存进度。进程中断回收过期租约，从最后已提交步骤重试。写结果前比较输入版本，过期结果不可覆盖。刷新续接，取消停止后续步骤。监测排队时间、失败、重试、停滞、内存峰值与磁盘余量 |
| 性能与告警 | 统计常规交互 P95 ≤1.5 秒、144 页纯文本解析 ≤90 秒且首进度 ≤10 秒、重算/雷区扫描/Diff 各 ≤2 秒。超时按步骤定位，OCR 与 Office 错峰限流。记录越权拒绝数、脱敏拦截数、外发请求与台账差额、Diff 失败和快照发布失败。台账不完整立即停用模型外发，证明缺失阻断发布 |
| 备份恢复 | Supabase 定时备份与私有对象独立备份配对，保存清单和摘要。预发按同一时间点恢复，核验组织权限、决策、文件校验值与任务重试不重复发布。将演练结果交 S5 和 S6 |

## 8. 首步 PoC 与后续验证

**M0 为 1–2 天的实施门禁，本规划 PR 未运行 PoC。** 按 [计划 M0](bid-workbench-v1.plan.md#工作顺序) 先构建，再做安全与离线验证，最后做单机资源验证。

| 验证项 | 通过证据 | 未通过时 |
| --- | --- | --- |
| DSH 版本和插件 | 相同锁定输入可重复构建，插件实际加载，预览按指定锚点联动并显示当前账号水印 | 核实插件入口与构建格式，记录最小复现。打包持续阻断时交负责人评估 §7.1 方案 B |
| 权限、出站、离线 | 运行时工具清单、受控路由、拒绝记录、模拟接收器字段与台账逐笔相符。无密钥及离线模式均无模型网络请求 | 不放行未受控插件，不允许绕过守卫或改为前端保存密钥 |
| 单机资源 | 同规格限额下提供进程峰值、整机峰值、队列时延、两用户操作与任务完成记录。OCR 和 Office 可限流且无内存耗尽或丢任务 | 先限流错峰重测，记录目标规格缺口，未实测不标通过。持续阻断再报回退决策 |

M2 再核对低置信度复核、清洗及本机向量召回，M3 验证 DOCX 节点到预览页的定位，M6 验证套打分页、附件和逐字复验，M7 在预发验证失效豁免、并发发布、全链路性能与恢复。各项证据归入对应里程碑 PR。
