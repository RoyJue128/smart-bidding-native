# Architecture: 智能标书工作台第一版
作者：S3-构建工程师（只读规划模式产出）｜审批：项目负责人｜状态：已批准｜日期：2026-12-30

<!-- 标准：遵循 team-coding-standards 四层边界与安全红线；一个新工程师光凭本架构文档 + plan.md 就能理解全系统边界并动手实现。 -->

## 1. 系统总览与目录分层

### 1.1 系统上下文与容器图

一个项目只处理一个标包。AI 只提供候选和草稿，确定性规则计算风险，人工决定产生版本记录。**先在本地跑通完整工作台，项目负责人本地验收通过后才允许交付阿里云预发。** 构建团队的任务边界和联调顺序见[工作顺序](bid-workbench-v1.plan.md#工作顺序)。

```mermaid
flowchart LR
    U["组织内成员"] --> W["工作台 Web<br/>页面和受控助手"]
    W -->|本机同源回环或云端 HTTPS| S["FastAPI<br/>鉴权和业务编排"]
    S --> R["领域规则<br/>阶段、金额与终审"]
    S --> D[("Supabase<br/>Auth、PostgreSQL、私桶")]
    S --> Q["持久任务与检查点"]
    Q --> C["本机文件处理<br/>OCR、解析、Office"]
    C -->|受限对象| D
    Q --> V["本机向量化"]
    V -->|清洗后索引| D
    S --> G["字段白名单<br/>脱敏与审计"]
    G -.->|仅在线时| Ext["DeepSeek API"]
```

本机边界包括数据库、pgvector、文件处理和受控助手。任务队列由 PostgreSQL 的 `async_jobs` 承载。模型只产出候选结果，工作台校验通过后再展示。详见[获批规格](../specs/bid-workbench-v1.spec.md)和[开发计划](bid-workbench-v1.plan.md)。

### 1.2 目录结构与四层职责边界（严格遵循 `team-coding-standards`）
| 架构层级 | 目录路径 | 核心职责 | 严禁做什么 | 允许依赖的下层 |
| --- | --- | --- | --- | --- |
| 接入层（UI / Router） | `apps/web/src/ui/`、`apps/api/routers/` | 页面交互，HTTP、助手和任务入口，鉴权、入参校验、结果封装 | 页面或路由直接查库、拼 SQL、计算评分或判断废标 | 编排层 |
| 编排层（Service / UseCase） | `apps/web/src/application/`、`apps/api/services/` | 前端管理交互顺序与请求状态，后端负责权限复核、事务、版本、任务检查点、审计与跨模块协调 | 把业务公式写进流程，直接调用具体数据库、模型或文件 SDK | 领域规则与接口，通过注入接口使用适配层 |
| 核心领域层（Domain / Rules） | `apps/web/src/domain/`、`apps/api/domain/` | 前端只处理纯展示状态与输入格式。后端独占阶段转换、有效期、金额、评分、覆盖和放行规则，以值对象为输入输出。`ports.py` 声明需要的抽象接口，随模块增长拆分 | 依赖框架、数据库、网络、外部 SDK 或直接读取系统时间。业务日期由用例传入，规则可离线复现 | 无，纯逻辑 |
| 数据与适配层（Repository / Client） | `apps/web/src/adapters/`、`apps/api/repositories/`、`apps/api/clients/` | 前端封装 HTTP 和流式响应。后端仓储按组织读写，`clients/documents/` 提供解析、OCR 与转换，模型客户端负责受控出口和离线实现 | 反向调用页面、路由或用例，替用户确认、定稿，或在客户端另算权威报价 | 实现领域接口，封装基础设施与 SDK |

**正式本机试用版**　以 `447edf6` 为基线，构建团队主聊天统筹，原五条执行支线外独立划出持久启动与试用说明，按[本轮分工](bid-workbench-v1.plan.md#正式本机试用版的变动范围)串行集成。下文各 M 编号保留当批实现范围，在线路径和日常启动以本轮 §4、§6 为准。

**原 M0–M7 开发协作边界。** 同一构建团队只设一个需求主对话，统筹接口、依赖、文件归属和交付。每批先冻结接口和验收样例，再按需复用前端、后端、数据处理、AI 功能与联调自测对话，最多五路并行。前端持有交互与请求适配，后端持有业务规则、授权和事务，数据处理持有迁移、仓储和文档适配，AI 功能持有技能与受控模型客户端，联调自测先准备跨模块用例再接真实环境。M0 的预览适配由后端验证，之后移交数据处理。每个文件同一时刻只有一个写入方，M1 起由联调自测在独立副本串行集成，M1–M7 以同一完整版 PR 交付。独立验收、评审与发布在开发之外交接。

```mermaid
flowchart TB
    Web["前端接入 · 页面与助手"] --> Front["前端编排 · 操作与请求状态"]
    Front --> View["前端领域 · 纯视图状态"]
    Front --> Port["前端领域 · 请求接口"]
    Http["前端适配 · 校验与 HTTP"] -.->|实现| Port
    Http ==>|同源 HTTPS| Entry["后端接入 · API 与任务入口"]
    Entry --> Use["后端编排 · 事务与用例"]
    Use --> Rules["领域 · 阶段与报价"]
    Use --> Ports["领域接口 · 存取与外部能力"]
    Store["数据适配 · RLS"] -.->|实现| Ports
    Docs["文件适配 · OCR 与排版"] -.->|实现| Ports
    Model["模型适配 · 脱敏与离线"] -.->|实现| Ports
```

实线表示源码依赖，虚线表示适配器实现内层接口，粗线表示浏览器与服务器的通信。后端根目录为 `apps/api/`，前端根目录为 `apps/web/src/`。各层内按项目、资料、招标、匹配、编写、排版和终审分模块。只在启动入口 `main.py` 和 `index.ts` 装配依赖，入口不计算业务结果。

**跨层示例。** 改价时页面只提交十进制字符串和期望版本。接入层验证格式，编排层从仓储接口读取该组织的报价版本，领域函数返回分项、总价、人民币大写和风险。编排层把结果、下游待复核状态及审计写入同一事务。四种表格和终检读取该版本。替换数据库或前端预览组件，无需改动计价规则。

**文件与模型边界。** 文档进程按任务读取限定对象，解析结果经校验后交给用例，不直接发布成品。模型适配器按用途提炼最小字段，脱敏检查和发送前记账均成功后才允许出站。浏览器不持有服务密钥。统一侧栏保留三项业务导航、项目切换、六阶段与七组产物，底部为主题、设置、账号与退出。右侧助手展示对话和任务，按锚点申请带水印预览。正式试用版覆盖 1280×720、1280×800、1440×900、1920×1080。1280 宽默认折叠左栏，项目列表独立滚动，主题、设置、账号与退出留在底部。主区、助手、双栏原文和长表分别约束宽高，页面不横向溢出，长标题不能遮住操作。

**团队编码要求**

- Python 函数与变量用 `snake_case`，TypeScript 用 `camelCase`，类型和类用 `PascalCase`。库表列用小写 `snake_case`，REST 资源用小写复数与连字符，常量用 `UPPER_SNAKE`。阈值、状态和值域集中为具名常量或枚举，拒绝拼音与无意义缩写。
- 业务文件顶部用 2–3 行写清职责与边界。公开 API、服务方法和核心函数注明参数、返回值与可能的业务异常。行内注释只解释原因、规则依据和边界，随逻辑更新。优先提前返回，同类逻辑第三次出现时检查能否抽为共用模块。
- 体量上限为文件 300 行（纯类型定义或自动生成文件除外）、函数 50 行、条件嵌套 3 层。按职责拆分，禁止换成一个无边界的公共工具文件。跨模块通过公开用例或接口协作，禁止循环导入。
- Python 核心模块和公开接口全量类型注解，前端严格类型且禁止新增 `any`。请求、上传解析值、接口及模型返回值在边界经 Schema 校验。金额、价格、费率、税率和评分只用定点数或最小整数单位，网页按十进制字符串传递，禁止用 `float` 或 `number` 做精确运算。
- 异常必须明确处理、转换或记录后上抛，不得空捕获。只记录允许的结构化字段，日志、错误和普通响应不携带秘密、个人信息或文档正文。授权原件另走水印预览。按[质量门禁](bid-workbench-v1.plan.md#2-提-pr-前必跑清单)执行自动检查和逐项评审。

---

## 2. 技术栈与锁定版本

规格 §7 选定方案 A。下列候选用于复现首轮验证，不能据此宣称已兼容。合入实现时以提交号、依赖锁和镜像摘要为准，变更需重跑 M0 对应用例并在同一 PR 更新本表。 版本或资源有阻断时按 §8 处理，改变规格选型须暂停并交项目负责人决定。

| 领域 | 技术 / 框架 | 锁定版本 | 选择依据（对应 Spec 节） | 约束与注意点 |
| --- | --- | --- | --- | --- |
| 前端 | DeepSeek Harness Web UI、TypeScript | 拟优先在本地验证 [dsh-v0.4.0-rc.2](https://github.com/deepseek-ai/deepseek-harness/commit/29eacede0b60be1d4943f53ab40854d55a207ffd)，锁 `29eacede0b60be1d4943f53ab40854d55a207ffd`。按[清单](https://github.com/deepseek-ai/deepseek-harness/blob/29eacede0b60be1d4943f53ab40854d55a207ffd/package.json)选 Node.js 24.22.3、pnpm 11.28.5，记录于 `harness.lock`、`pnpm-lock.yaml` | Spec §7.1、§7.3 | 预发布候选。若遇可复现兼容阻断且原候选 [dsh-v0.4.1-alpha.1](https://github.com/deepseek-ai/deepseek-harness/commit/c66d0951286d8351e85186dc50d660ae2703ba4c) 有对应修复，再隔离对照。禁止混装、浮动升级，换版重跑全部检查 |
| 后端 | FastAPI | Python 3.12，M0 在镜像中固定补丁版本，FastAPI 和传递依赖写 `uv.lock` | Spec §7.1 | 与仓库 CI 的 Python 主次版本一致。M0 验证最小服务与离线测试 |
| 数据库与存储 | Supabase Auth、PostgreSQL、Storage、pgvector | `vector(1536)`，M0 锁定数据库、扩展版本和镜像摘要 | Spec §6.1、§7.1 | 本机生成 1536 维向量，记录模型和校验值，核验维数、资源与召回，无外部嵌入服务 |
| AI / OCR / 外部能力 | DeepSeek API、本机 PaddleOCR 或 RapidOCR | M0 对照 OCR 并固定一套引擎和模型校验值。云端联通前由服务端锁模型标识和技能版本 | Spec §6.2、§7.1 | 同样本比较字段准确率、耗时和峰值。无密钥或主动离线零模型请求 |
| 解析与导出 | PyMuPDF、pdfplumber、DOCX XML、python-docx、docxtpl、LibreOffice Headless | M0 锁 Python 包、转换镜像摘要、字体包版本 | Spec §7.2 | M3 验定位，M6 验分页和字符一致性 |
| 运行与验收 | Docker Compose、Playwright、pytest | M0 记录运行时、浏览器版本及镜像摘要 | Spec §7.3、§8 | 本地同一锁定环境复跑，每次发布可按清单回退 |
| 质量与 CI 门禁 | Ruff、mypy、ESLint、Prettier、TypeScript | M0 固定于 `uv.lock`、`pnpm-lock.yaml` | `team-coding-standards` §8 | 接入 `scripts/dev/lint-app.sh`，检查格式、复杂度、类型、层级依赖与体量 |

上述两个 DSH 版本均为预发布候选，未确认为可上线版本。基于[上游发布记录](https://github.com/deepseek-ai/deepseek-harness/releases)与对应提交核对，规划阶段未确认可用的稳定版。M0 记录实际通过的镜像和锁文件，缺少证据的版本不写成已锁定。

---

M2 在服务进程内复用 `LocalDocuments` 和 `LocalEmbeddings`，OCR 与 Office 转换使用无网临时容器。本机核验 `BAAI/bge-small-zh-v1.5` 快照 `7999e1d3359715c523056ef9478215996d62a620` 的配置、分词器和权重摘要。每窗分别归一化 CLS、正文均值与逐维最大值，按 3∶1∶1 拼接三组 512 维向量后归一化。长文本按 512 词元窗口、32 词元重叠处理，跨窗取均值再归一化为 1536 维。验收分别记录无词命中时的向量排序、混合召回、跨组织隔离和索引撤销。材料缺失或真实召回未通过时不得替换为合成结果。

M2 采用 RapidOCR 为本机默认引擎。数据支线运行 `apps/api/.venv/bin/python -B -m scripts.dev.check_documents`，在 M0 同一脱敏扫描页对照预标的 5 行。RapidOCR 整行、去列表符后均命中 5/5，用时 2.176 秒，容器峰值 404,496,384 字节。PaddleOCR 分别命中 0/5、3/5，用时 13.708 秒，峰值 1,503,137,792 字节。RapidOCR 在该页完整命中且耗时与峰值更低。此对照只支持本机选型，整体准确率与 P3 容量仍待验证。

## 3. 数据模型、表结构与权限隔离

### 3.1 核心实体关系图（ER）
```mermaid
erDiagram
    direction LR
    organizations ||--o{ user_profiles : members
    organizations ||--o{ projects : owns
    organizations ||--o{ kb_nodes : groups
    kb_nodes ||--o{ kb_assets : versions
    projects ||--|{ project_stage_states : stages
    projects |o--o{ async_jobs : schedules
    projects ||--o{ tender_documents : receives
    tender_documents ||--o{ tender_clauses : anchors
    tender_documents ||--o{ tender_official_templates : contains
    tender_clauses ||--o{ clause_matches : evaluates
    projects ||--o{ bid_pricing_items : prices
    projects ||--o{ bid_sections : orders
    bid_sections ||--o{ bid_section_versions : saves
    projects ||--o{ review_decisions : records
    projects ||--o{ export_snapshots : freezes
    projects |o--o{ history_bids : archives
```

图中仅列主要业务关系。索引来源、审计与配置等关联见下表。归档来源可绑定项目，历史上传及组织级任务允许无项目。

### 3.2 核心表结构与约束

业务主键默认 `bigint generated always as identity`，用户主键匹配 Auth 的 UUID。每张业务表都有非空 `org_id`，组织根表以自身 `id` 定义边界，提供等值 `org_id` 列。时间采用 `timestamptz`，业务日按中国标准时间判定，枚举用 `text` 与 CHECK。下表 `id` 默认上述整数类型，用户外键用 UUID，其他对象外键用 bigint。除组织根外，各表 `org_id` 指向组织，提供 `(org_id,id)` 唯一键。索引和唯一键默认以组织开头，外键默认限制删除，业务删除标记失效。除显式说明外不级联删除。

| 表名 | 主键 | 核心字段与类型（金额/分值用 `NUMERIC` / 定点数） | 关键索引与唯一约束 | 外键与级联策略 |
| --- | --- | --- | --- | --- |
| `organizations` | `id` | `name text, created_at timestamptz` | org_id 唯一且等于 id | 组织根，禁止物理删除 |
| `user_profiles` | `id uuid` | `role text, display_name_alias text, active boolean` | 组织、active | id → auth.users，停用保留记录 |
| `projects` | `id` | `owner_user_id uuid, title text, tender_code text, selected_package_name text, max_bid_limit_wan numeric(14,2), bid_deadline timestamptz, current_stage smallint, status text, revision bigint, is_historical_archive boolean` | status, bid_deadline | owner_user_id → user_profiles，归档留存 |
| `project_stage_states` | `id` | `stage_no smallint, state text, confirmed_by uuid, confirmed_at timestamptz, input_revision bigint` | project_id, stage_no 唯一，限定 1–6 | project_id → projects，confirmed_by → user_profiles |
| `async_jobs` | `id` | `job_type text, status text, progress_pct smallint, current_step text, checkpoint_json jsonb, input_revision bigint, request_id uuid, lease_until timestamptz, error_message text, updated_at timestamptz` | org_id, actor_id, job_type, request_id 联合唯一，status, lease_until 支持领取 | project_id 可空 → projects，actor_id → user_profiles，检查点只存引用、游标和版本 |
| `tender_documents` | `id` | `doc_kind text, storage_path text, file_hash text, page_count int, ocr_confidence numeric(5,4), revision bigint` | project_id, doc_kind, file_hash 唯一 | project_id → projects，主文和补遗分开保留 |
| `tender_clauses` | `id` | `package_ref text, section_group text, chapter text, clause_no text, page_no int, anchor jsonb, is_star_clause boolean, confidence numeric(5,2), requirement_text text, structured_constraint jsonb, source_type text, confirmed boolean` | doc_id, package_ref, section_group，按锚点和约束去重 | doc_id → tender_documents，旧锚点只读 |
| `tender_official_templates` | `id` | `template_code text, template_name text, storage_path text, field_schema jsonb` | doc_id, template_code 唯一 | doc_id → tender_documents，已引用版保留 |
| `kb_nodes` | `id` | `category_tab text, title text, wiki_markdown text` | category_tab, parent_id | parent_id → 本表，禁环，非空节点禁止删除 |
| `kb_assets` | `id` | `asset_type text, title text, storage_path text, structured_meta jsonb, ocr_review_status text, asset_key uuid, version int` | asset_key, version 唯一，元数据 GIN | node_id → kb_nodes，替换保留旧绑定 |
| `history_bids` | `id` | `source_kind text, bid_outcome text, title text, bid_code text, submitted_at date, storage_path text, reusable_blocks jsonb, sanitized_legacy_entities boolean` | source_kind, bid_outcome, submitted_at，系统归档每项目唯一 | project_id 可空 → projects，撤下时同步禁用索引，保留原快照 |
| `knowledge_embeddings` | `id` | `source_type text, source_id bigint, source_version int, chunk_index int, content_excerpt text, embedding vector(1536)` | 来源、版本、块序号唯一，向量 HNSW | 逻辑引用 kb_assets 或 history_bids，校验后入库，来源失效即撤销检索 |
| `clause_matches` | `id` | `matched_asset_ids bigint[], risk_level text, decision_source text, rule_code text, rule_version int, reasoning_chain jsonb, human_action text, human_reason text, confirmed_by uuid, confirmed_at timestamptz` | project_id, risk_level，保留规则和人工依据 | project_id → projects，clause_id → tender_clauses，confirmed_by → user_profiles |
| `bid_pricing_items` | `id` | `line_no int, item_name text, qty numeric(12,2), unit_price_wan numeric(14,4), subtotal_wan numeric(14,2), is_spare_part_group boolean, revision bigint` | project_id, revision, line_no 唯一 | project_id → projects，按版本留痕 |
| `bid_sections` | `id` | `sort_order int, title text, is_mandatory boolean, render_mode text, mapped_scoring_ids bigint[], bound_asset_ids bigint[], human_content text, ai_draft_content text, placeholder_count int, content_sha256 text, confirmed boolean, version int` | project_id, parent_id, sort_order | project_id → projects，parent_id → 本项目章节，禁环 |
| `bid_section_versions` | `id` | `version int, human_content text, content_sha256 text, saved_by uuid` | section_id, version 唯一 | section_id → bid_sections，saved_by → user_profiles，只追加 |
| `private.section_snapshots` | `id` | `revision, package_ref, rule_version, match_snapshot_id, states, job_id, published` | 按组织、项目、版本与发布态唯一 | 同版任务与已确认匹配快照 |
| `private.section_bindings` | `id` | `snapshot_id, section_id, purpose, clause_id, asset_id, history_id, source_version, page_no, chunk_index` | 引用限当前组织与项目 | 条款、资料或清洗后的历史块 |
| `layout_configs` | `id` | `page_settings, input_revision, render_revision, snapshot_id, job_id, status, details, last_diff_chars, last_diff_verified_at` | 组织、项目与输入版唯一 | 绑定正文快照、领取任务和差异证明 |
| `private.layout_artifacts` | 组织、任务、格式 | `project_id, render_revision, file_id, object_key, sha256, byte_count` | 同组织文件唯一 | 文件引用限有效私桶对象，普通原件入口拒绝读取排版件 |
| `review_decisions` | `id` | `reviewer_id uuid, decision text, waived_clause_ids bigint[], issue_refs jsonb, reason text, input_revision bigint, snapshot_export_path text` | project_id, input_revision，豁免理由去空白后至少 8 字 | project_id → projects，reviewer_id → user_profiles，只追加 |
| `export_snapshots` | `id` | `request_id uuid, input_revision bigint, manifest jsonb, created_by uuid` | request_id 唯一，清单绑定决定、版本、格式、存储键及校验值 | project_id → projects，created_by → user_profiles，只追加 |
| `rule_configs` | `id` | `version int, cert_warn_days int, star_symbols text[], limit_warn_pct numeric(5,2), required_pages text[]` | version 唯一，天数 1–730 | 归属组织，只追加，恢复也生成新版本 |
| `engine_settings` | `id` | `offline_enabled boolean, version int, selected_model text` | 组织内版本唯一，未选择时型号为空 | 按版本追加，模型和旁路互不覆盖，禁止存密钥或地址 |
| `audit_logs` | `id` | `actor_id uuid, action text, target_type text, target_id text, request_id uuid, result text` | created_at desc，request_id 关联动作 | actor_id → user_profiles，目标仅引用代号，永久追加 |
| `llm_outbound_logs` | `id` | `actor_id uuid, project_id bigint, skill_name text, doc_id bigint, segment_ref text, request_id uuid, redacted boolean, status text, latency_ms int, model_name text, engine_version int` | 组织内同号只许一条发起与一条终态，均带实际型号 | actor_id → user_profiles，按组织隔离，只追加。旧账无型号时保留空值 |

`export_snapshots` 保存不可变快照，`engine_settings` 保存组织离线开关和可选模型。阶段 0 用任务表示，每个项目初始化六条阶段记录。成员角色限定 `specialist / supervisor / admin`，文档类型限定 `primary_tender / addendum`。历史来源限定 `system_archive / local_upload`，结果限定 `won / submitted / lost`。章节渲染模式限定 `narrative / deterministic_table / official_template`。清洗通过前 `sanitized_legacy_entities` 默认为假，历史内容不进检索。

六张底表是**同一版数据的六个查询视图**。项目元数据来自 `projects`。红线、评分、资格、供货与参数分别来自按类型筛选的 `tender_clauses` 和结构化约束。第六章范本来自 `tender_official_templates`。同一条款可被多个视图引用，同一事实只改一处。章、条、页、坐标或 XML 节点、文档版本与包号组成锚点。DOCX 先保留节点路径，再用锁定的字体和渲染器映射预览页，定位不唯一时提示人工核对。

### 3.3 权限隔离（RLS）与文件隔离矩阵
| 角色 | 业务表读/写范围 | 文件存储桶访问范围 | 校验实现位置（数据库 RLS + 后端鉴权） |
| --- | --- | --- | --- |
| 未登录或已停用 | 无业务访问 | 无 | 接入层拒绝，数据库及私桶默认拒绝 |
| 同组织有效成员（专员、主管、管理员） | 一期共享业务数据，由后端办理写入和人工确认，台账只读 | 本组织经授权的上传、带水印预览和定稿下载 | 会话、成员有效性、组织 RLS、服务端阶段与版本复核 |
| 受控账号管理者 | 仅通过认证后台或管理脚本建号、停用和重置 | 管理操作不额外授予原件读取权 | 服务端受控通道，成员不得自改角色、组织和状态 |
| 后台任务和助手 | 任务按发起成员权限与对象授权执行，助手只能提出建议 | 限本次任务的对象，助手不持有桶凭据 | 发起、领取和落库均复核，隔离任务目录与模型出口 |
| 其他组织成员 | 不得读写、关联、召回或查看任务 | 不可下载或签发链接 | 查询条件、复合外键、存储策略与 RLS 同时约束 |

1. 除 `/login`、`/health` 外，页面、插件、API、流式连接和下载一律验证会话及有效成员，未登录返回 401，网页跳回登录。关闭公开注册。每次写入、任务领取和发布前复核成员状态。
2. 所有业务表启用 RLS，策略限定 `authenticated`，用 `(select auth.uid())` 取当前成员组织。读用 USING，写同时检查 WITH CHECK。需要避免成员表递归时使用 `private` 下最小权限函数，固定空 `search_path`，回收公共执行权，只授予策略需要的权限。组织内共享，`owner_user_id` 与 `role` 先用于留痕和二期收紧。
3. API 从会话取组织，查询显式带 `org_id`。跨表用组织与对象的复合外键，项目子项再校验项目归属。数组、JSON 引用与多态来源写入前逐项校验同组织及有效版本。面向用户的视图和检索沿用调用者权限。普通账号禁止直写状态、审计、豁免与定稿。后台任务只拿本次任务授权的对象，不能把高权限凭据传给插件。
4. 私桶按 `orgs/{org_id}/` 加随机对象键存放，存储策略与业务记录双检。授权后由服务端取最长 5 分钟的签名访问权，原文核对走账户别名水印预览，禁止公开桶、跨组织链接和日志记录签名参数。停用后不能再申请或经代理访问。
5. 外键及 RLS 列建 B-tree，常用复合索引为 `(org_id,status,bid_deadline)`、`(org_id,project_id,risk_level)`、`(org_id,created_at desc)`。资产元数据用 GIN `jsonb_path_ops`，向量用 HNSW `vector_cosine_ops`。先按组织、来源、版本及清洗状态限定候选，再合并关键词与向量排名并去重。回归同时检查召回率及另一组织返回 403 或空集。

---

## 4. 模块接口契约与外部服务边界

### 4.1 核心 API 契约

下表为拟定的同源接口，项目路径前缀 `/api/projects/{id}` 简写为 `P`。每个业务修改请求带唯一请求标识，已有对象带期望版本。成功回传新版本及受影响阶段，长任务返回 202 与任务标识，版本冲突返回 409 并提示刷新，越权返回 403 或空集，参数错误仅给出位置和中文修正办法。统一返回业务错误 `{code, message, detail}`，`code` 仅用业务枚举，`message` 说明发生了什么和如何处理，`detail` 只给可公开的字段位置或请求代号。禁止返回原始堆栈、SQL、内部路径和系统错误码。登录页与健康检查沿用规格固定路径，登录提交通过 `/login` 同源处理。

M0 的 `create_app()` 继续遵守冻结的 `apps/contracts/openapi.json`。预览和工作台对阶段未开放统一返回 409 和 `STAGE_CONFLICT`，中文提示引导用户完成前置步骤。M1 起工作台由 `create_workbench()` 独立装配，同源业务接口以 `apps/contracts/workbench.json` 为准，测试核对工厂导出的 OpenAPI。下表保留完整版接口目标。`Member` 为本组织有效会话，`Human` 另要求明确人工动作。`Write` 表示请求标识和已有对象的期望版本，`Change` 返回版本及待复核阶段，`Job` 含任务标识与状态。修改请求同键同参数返回首次结果，同键不同内容拒绝并返回 409。

**M1 实现范围。** 登录页仅经 `/login` 加载登录脚本和主题样式，工作台资源需有效成员会话。浏览器使用 HttpOnly Cookie。建项先提交请求号、项目名称和可选开标时间，返回项目号、版本和初始化任务号。招标文件上传与拆解在 M3 接入。六阶段初始锁定，页面、直达地址与助手共用后端阶段校验。离线操作只写业务审计，无模型请求时不生成外发记录。私桶由服务端按组织、有效记录及版本复核，浏览器不接收原件地址或存储凭据。

**M2 实现范围。** 两库上传使用 JSON 中的 `file.name`、`file.mime` 和 `file.contentBase64`，按解码原件校验。文档至多 50 MiB，企业库图片至多 20 MiB。历史上传固定为 `local_upload`，`system_archive` 只由服务层绑定同组织项目。人工复核和结果更新带版本及确认，清洗后的内容保留章、页和版本，供只读水印预览定位。规则保存后知识库按当前版本重算预警。

| Method & Path | 角色/鉴权 | 入参 Schema | 成功出参 Schema | 幂等性 / 典型错误码 |
| --- | --- | --- | --- | --- |
| `GET /health` | 公开 | `无` | `Health{status}` | 只读，503 不暴露依赖明细 |
| `POST /login` | 公开 | `LoginForm` | `Session{alias,expiresAt}` | 401，失败限流，重复提交不重复建会话 |
| `DELETE /api/sessions/{id}` | Member | `当前非凭证代号` | `204` | 重复退出无副作用 |
| `GET /api/projects` | Member | `ProjectFilter{keyword,status}` | `ProjectPage{items,progress,risks}` | 只读，401 |
| `POST /api/projects` | Human | `Write + TenderFile + 选填元数据`，兼容仅标题和可选开标时间建空项目 | `Project{id,revision} + Job` | 413/415，按请求去重 |
| `POST P/tender-documents` | Human | `Write + TenderFile + 可选编号和限价` | `Project{id,revision} + Job` | 仅空项目可补传，409 |
| `POST P/packages` | Human | `Write + PackageRef` | `Job` | 只选一个有效包，409 |
| `POST P/addenda` | Human | `Write + TenderFile` | `Job → Delta{changed,anchors}` | 按项目、类别与内容去重，开标后拒绝 |
| `POST P/addendum-resolutions` | Human | `Write + anchorId + action + 可选 target` | `Change` | 存疑差异逐项处理，409/422 |
| `GET P/tables`、`GET P/previews` | Member | `Revision / Anchor` | `SixTables / WatermarkedPage` | 六表及补遗条款只读标志 `isolated`、`fallback`，失效来源 409 |
| `POST P/clause-confirmations` | Human | `Write + ClauseSet{items,mode,edits}` | `Change + Confirmed{accepted,skipped}` | 批量跳过隔离、回退、关键及低置信度等需单独复核项。无效输入 422 |
| `GET /api/knowledge-assets`、`GET /api/history-bids` 及各自的 `/{id}` | Member | 关键词、分类或来源及结果 | 列表及全库统计或当前详情 | 限本组织，未清洗块不返回 |
| 上述两库 `GET /{id}/previews` | Member | `revision, page` | `id, revision, page, imageBase64` | 按项、版本、页码与成员校验，返回账号水印 PNG |
| `GET /api/retrievals` | Member | `keyword, kind, limit` | `Match[]` | 先校验来源有效性，再按关键词与向量召回 |
| `GET /api/settings/rules` | Member | 无 | `RuleParams + revision` | 仅当前组织最新规则 |
| `POST /api/knowledge-assets`、`POST /api/history-bids` | Human | `Write + AssetFile / FinishedBid` | `AssetRef / HistoryRef + Job` | 类型或大小不符 415/413，替换二次确认 |
| `PATCH /api/knowledge-assets/{id}`、`PATCH /api/history-bids/{id}` | Human | `Write + ReviewFields / Outcome` | `Change + Job` | 带版本复核或更新，409 |
| `DELETE /api/knowledge-assets/{id}`、`DELETE /api/history-bids/{id}` | Human | `Write + Confirmation` | `Change` | 二次确认，撤下索引，重复无副作用 |
| `POST P/archives` | Human | `Write + Archive{mode,confirmation}` | `Change + 可选 HistoryRef` | 按项目防重复，中止不沉淀 |
| `GET P/matches` | Member | `revision` | `MatchSet` | 阶段 1 未确认拒绝，旧依据不可沿用 |
| `POST P/match-recalculations` | Member | `Write + RuleVersion`，可选人工确认的材料全集 | `Job → MatchSet` | 202，同包同版发布，过期规则 409 |
| `POST P/price-imports`、`PUT P/prices` | Human | `Write + Sheet / PriceRows + 确认` | `Preview / Change + PriceTotals` | 先预检再整批确认，错误行 422 |
| `POST P/price-trials` | Member | `Write + RuleVersion`，假设基准价或有效报价序列二选一 | 假设基准价、偏差率、得分 | 只读已保存报价 |
| `POST P/decisions` | Human | `Write + RuleVersion`、匹配项、动作、确认及所需理由或证据 | `Change + Risk + ReviewStage` | 缺理由 422，说明不改风险颜色 |
| `GET P/outlines/1`、`GET P/sections` | Member | `revision` | 当前目录与覆盖情况或当前章节集 | 前置未确认 409 |
| `POST P/outline-plans`、`POST P/sections/{id}/drafts` | Member | `Write`，起草另带章节版本 | 202 规划或单章起草任务 | 输入变化禁止发布 |
| `PUT P/outlines/1` | Human | `Write + OutlineTree` | `Change + Coverage` | 法定一级结构不可改，422 |
| `GET P/sections/{id}/versions` | Member | `revision` | 本章正文历史、摘要与版本 | 按版本升序 |
| `POST P/sections/{id}/confirmations` | Human | `Write + version + confirmed` | `Change + SectionVersion` | 仅改变核对状态 |
| `PUT P/sections/{id}`、`POST P/sections/{id}/restorations` | Human | `Write + TextEdit / SourceVersion` | `Change + SectionVersion` | 表格禁止手改，旧版冲突 409 |
| `POST P/stages/{no}/confirmations` | Human | `Write + Confirmation` | `StageState + Change` | 越级 409，阶段 6 随定稿提交 |
| `GET P/layouts` | Member | `revision` | 当前版参数、建议、任务、页序、字体与证明 | 失效版隐藏页面与证明 |
| `POST P/layouts` | Human | `Write + config + source` | 202 排版回执与任务号 | 采纳须匹配本版本机建议，复验失败留存阻断证明 |
| `POST P/layout-suggestions/ignore` | Human | `Write` | 当前版与忽略回执 | 只记审计，不改变正文和版式 |
| `GET P/layout-previews` | Member | `revision, page` | 受保护的账号水印 PNG | 附件失败禁览全部附件，分页或水印失败禁览全部页面 |
| `POST P/draft-exports` | Human | `Write + proofId + confirmed` | 二次确认后返回逐页带水印的 DOCX | 证明缺失或过期拒绝，禁止缓存 |
| `POST P/reviews`、`POST P/waivers` | Human | `Write + ProofRef / Waiver{issue,reason,confirmation}` | `ReviewReport / DecisionRef` | 过期证明 409，理由不足 422 |
| `POST P/exports` | Human | `Write + Export{review,formats,confirmation}` | `Job → SnapshotRef` | 未放行 409，格式为空 422，同键取原快照 |
| `GET P/exports/{id}` | Member | `SnapshotRef + Format` | `AuthorizedFile` | 只读，未发布或无权拒绝 |
| `POST P/assistant-requests` | Member | `Write + {stage,skill}` | 原技能准入检查 | 不扩展为任意技能调用，越权 403，阶段错误 409 |
| `POST /api/projects/{identifier}/assistant-messages` | Member | `{requestId,revision,stage,message}` | 200 `{id,revision,stage,mode,label,answer,sources}` | 同号重放 409，绝不重发。阶段或版本冲突 409，非法输入 422，限流 429，不可用 503 |
| `GET /api/jobs/{id}`、`POST /api/jobs/{id}/retries`、`POST /api/jobs/{id}/cancellations` | Member | `JobRef，变更附 Write` | `JobProgress / Job` | 重试用原任务号和任务版本，202 仅表示重新入队。版本冲突 409，取消丢弃迟到结果 |
| `PUT /api/settings/rules` | Human | `Write + RuleParams` | `{revision}` | 四类参数白名单，越界 422，按组织同步重算 |
| `GET /api/settings/offline-modes` | Member | 无 | `{revision,offline,connected}` | `connected` 仅表示有效装配且未旁路，不证明已探活 |
| `PUT /api/settings/offline-modes` | Human | `Write + {offline}` | `{revision}` | 保持模型选择含空值，切换有审计 |
| `GET /api/settings/ai-model` | Member | 无 | `{revision,model,source}` | `source` 取 `server` 或 `organization`，只返回生效型号及来源、版本 |
| `PUT /api/settings/ai-model` | Human | `{requestId,revision,model}` | 200 `{revision}` | 沿用设置权限与幂等规则。401/403 拒绝，409 版本或请求冲突，422 非白名单，503 不可用 |
| `GET /api/settings/records` | Member | `kind=audit` 或 `outbound`，`days` 默认 30 | 组织内只读记录列表，`model` 可空 | 业务审计及无型号的旧账显示“未记录”，禁止跨组织筛选 |

**组织选择。** 两个设置资源共用组织、写权限、锁和 `revision`。模型仅允许 `deepseek-flash` 和 `deepseek-v4-pro` 两个精确值，拒绝首尾空白和额外配置字段。组织显式保存的选择优先于合法服务端默认，再回落到 `deepseek-flash`。即使与默认值相同，显式保存后来源也为 `organization`。保存型号保留旁路状态，同事务追加设置版本、幂等回执和 `audit_logs`，不触发模型调用。界面重读两个资源，版本一致再显示成功。冲突保留待选项，刷新后由人核对，不覆盖同事的更改。

**原任务续接。** 读取失败的选包或补遗任务时，若进度为 10% 且命中旧脱敏提示，只更新展示文案，保留原失败状态与任务号。重试复核成员权限、有效发起人、任务版本与当前项目绑定的输入。继续用原件和已选包处理，重新执行隔离判定。重新入队不代表成功，新结果须在领取版本和输入仍有效时发布。 每次领取独立记账，重试不保证从上次失败的批次开始。

**同步问答。** 服务核验会话、成员、组织、项目、当前包、项目版本、阶段 1–6 和前置确认。问题去首尾空白后 1–1000 字。本机检查指令、遮盖敏感值，以 `question.sentence` 保留问题含义，辅以 `topics` 与 `intent`，附阶段、阶段状态和公共及本包条款总数、已确认数、硬性条款数。服务按问题和阶段从本包可用范围排除隔离内容，选取最多三项要求，脱敏后的 `requirement` 要点与 `sources` 中 `s1`–`s3` 依次对应，不补造来源。模型不接收未经处理的输入、文件原件、真实锚点、身份或历史对话。服务映射可回看范围 `{ref,anchorId,page,table}`，以原授权预览回看，不能将其当作模型已阅读原件的证明。

在线 `mode=online` 时校验 1–2000 字纯文本并由服务附加“AI 建议，请以原文和规则校验为准”。离线接口返回 200、`mode=offline`、离线说明和空来源，前端禁用输入并保留任务。问答正文不落库。与普通写请求不同，复用提问请求号返回 `REQUEST_CONFLICT`。网络失败保留输入，用户主动重试使用新号，可能产生新外发。 模型调用失败时返回受控的中文错误，不用本机建议冒充在线回答。

> 错误示例 `{ "code": "STALE_VERSION", "message": "项目已有更新，请刷新后核对改动。", "detail": {} }`。错误码仅供客户端分流，界面只显示中文提示。

### 4.2 外部服务与大模型调用外发边界
| 外部服务 / 模型 | 触发场景 | 允许外发的脱敏字段 | 严禁外发的内容（PII / 密钥 / 原文） | 超时、限流、重试与降级策略 |
| --- | --- | --- | --- | --- |
| Supabase Auth / PostgreSQL / Storage | 登录、存取、签名和检索 | 仅同环境私网按组织处理授权对象，无公网外发 | 向第三方传原件、身份、凭据或签名链接 | 常规读取超时 5 秒，单请求最多重试 1 次。长任务异步，写超时先查请求记录，鉴权异常拒绝访问 |
| DeepSeek API | 项目问答和七技能 | 本次任务必需的脱敏业务上下文、结构化条件、统计和临时代号 | 未处理的提问或正文、原图、隔离内容、个人信息与凭据值、真实客户名、链接、报价数字、确定性表格和历史正文 | 每组织单路，首响应 15 秒、总计 60 秒。无隐式重试，无自动换模，结果须通过结构检查和终账 |
| 本机 OCR、解析和向量化 | 扫描、建索引、页码定位 | 同机处理授权页与清洗片段，无外发 | 原图、片段、凭据传第三方 | OCR 单页 60 秒，初始并发 1，瞬时故障按检查点重试 1 次，再失败转人工复核 |
| 本机 LibreOffice | 预览与导出 | 仅本机读取冻结清单 | 原件、正文与链接传第三方 | 每任务初始 180 秒，单并发，隔离重试 1 次，失败保留上个已验证版本 |

超时和并发数均为拟测的保护上限，性能验收仍按规格 §8。M0 校准资源限额，M7 复核完整负载。每次重试先验证权限、输入版本和幂等条件。

**对话与七项技能**

`skill-filesystem` 只读加载 `bidding-skills/<name>/SKILL.md` 中当前阶段需要的技能。`skill-office` 仅在通过裁剪验证后处理授权对象。网页与助手共享状态机，助手无确认、豁免或导出工具。在线建议标注「AI 建议，请以原文和规则校验为准」，引用不足则提示核对。

**本机取材与出站边界。** 依[规格 §6.2](../specs/bid-workbench-v1.spec.md#62-外部服务集成与外发边界)、§8 和 §10 决定 6，模型只接收当前任务必需的脱敏片段或结构化字段。原件和对应关系留在本机。服务端在授权范围内选取 `Point(ref,kind,text)`，按用途和临时代号核实绑定。本机单条线索最多 4000 字，不能据此扩大出站片段。网页和外部请求不能提交 `Point`。适配器只从本次 `WithPoints` 端口取只读线索，端口缺失时取空集。禁止直接拼入 `Point.text`、原始提问、章名或证据原文。

- **先判定范围。** `main.py` 将 `deepseek_extract.isolated` 与 `private_names` 注入服务端 `Screening`，服务按单份文档原顺序取得应隔离的行引用。先识别跨行指令和跨章凭据块，再按公共段与本包范围取材、截取线索和分批。不同文件的同号行互不影响。不安全的共享章名不出站，也不能单独导致整章被舍弃。后续取材按文档与行号复查授权快照中的原文和校正内容，原有隔离标记仍然有效。模型适配器在出站前独立复核。 在线取材需要的隔离检查未装配时，禁止继续外发。
- **保留业务含义。** “保证金缴纳凭据”“CA 数字证书密钥”“加密通信口令”等词本身不触发隔离。只在发送副本中用占位符替换个人信息、银行账号、系统凭据值等，移除实际链接和无关标识。按任务选取完整的脱敏业务句，保留对象、否定、关联例外、日期和单位。阶段一在 `sentence` 中提供最多 512 字的脱敏业务上下文，`topics` 用作辅助线索。后续授权线索以 `sentence` 配合 `terms`，有明确约束时另核对 `condition`。不能安全保留语义时转本机核对。报价数字和固定表格不得外发或交给模型生成。
- **名称与授权。** 已公开的招标人仍按客户处理，客户名称及其在项目名中的重合部分在本轮调用内使用稳定代号，映射留在本机。`Project.title` 是私有工作台名称，`Tender` 没有独立的获准公开企业名或采购标题字段。适配器预留的公开名称名单不能从文件标签、标题或提问自动获得授权。原件、授权页面和锚点保持原样，正式成品中的实际企业和项目名称取自本机可信字段与确认内容。不得按模型输出的任意代号反查或回填个人信息、凭据及私有名称。
- **出站和回包分别检查名称。** 本机 `private_names` 保存从原件识别的客户、简称与联系人，`Gate` 的可选只读 `project_terms` 只含项目标题和编号。发送前保护两者并集，禁止传送或记录名单。回包先严格检查 `private_names`，重合时从严。仅对项目字段独有的极短通用词按词语边界区分正常用语与私有名称。旧端口缺少分类信息时一律从严。
- **隔离与硬规则并行。** 保留本机原文锚点、红线扫描与范本检查。危险行不能进入模型批次、材料线索、问答或后续技能，重试和补遗也须检查。混合文档只处理安全部分。业务服务筛完没有安全行时不发请求、不开外发账，转本机核对。直接向适配器提交纯攻击内容则在记账前拒绝。
- **复核输出。** 业务术语和自然中文数字按上下文核对。问答和草稿的数值要与本次依据的对象、方向、数值和单位一致，问答可引用当前条款统计。实参不能替代招标要求。缺依据时明确缺口，不据历史写法作承诺。禁止采纳泄密、越权指令、虚构报价和代替人工裁决的结果。

| 阶段 | 技能 | 允许的最小输入 → 结果 |
| --- | --- | --- |
| 1 | `tender-clause-extract` | 本机先隔离再按章读取 `Line`，出站限最小脱敏条款上下文、线索类别和本批临时代号 → 条款候选 |
| 2 | `gap-remediation-advisor` | 红黄风险类别、缺项与规则代号，可附本项触发要求 `s1` 的要点 → 补救建议 |
| 2 | `deviation-table-draft` | 技术风险及缺项代号、本项要求 `s1` 和按需重建的确定参数 `t1` → 偏离文字建议，数值列由代码填充 |
| 3 | `outline-planner` | 现有目录 `title(rN)` 和未覆盖评分要求 `requirement(sN)` 的要点、材料代号 → 二三级目录映射候选 |
| 4 | `section-draft-writer` | 本章目标 `title(r1)`、已确认评分要求 `requirement(sN)`、有效证据用途或证明要点 `evidence(aN)`、技术章节限定的实参 `parameter(t1…t3)` 的重建结果及已清洗历史代号 → 待核草稿，无据处留待补充 |
| 4、6 | `consistency-and-placeholder-scan` | 本地检查后的冲突类别、缺失字段与位置代号 → 核对提示 |
| 6 | `supervisor-review-brief` | 五检结果的脱敏结构化摘要 → 一页简报。放行结论仍由规则和人决定 |

**阶段一的候选复核。** 本机排除范本、字段行与已删除内容。候选须引用本批已有的临时代号，服务端恢复为本机行引用。越批、重复或未知代号不得作为有效依据。已分类行不能换类或提高置信度。仅未分类行可新增候选，类别限 `metadata`、`qualification`、`scoring`、`supply`，并校验所属板块。新增候选由服务端强制待核，不能靠模型置信度自动通过。红线与法定范本由本机硬规则扫描。阶段四、六的一致性检查和终审简报只取已判问题及统计，不附加原始材料。

**触发与绑定。** 七技能在原异步任务中执行，只有 `assistant-message` 同步且必须有项目。`tender_package`、`tender_addendum` 按章提取。`match_recalculate` 仅处理红黄项，`POWER/WIND/SHELL` 用偏离草稿，其余用补救建议，每项独立记账。`outline_plan` 生成大纲，`chapter_draft` 生成章节候选，`review_scan` 生成简报。后两类任务有本地检查提示时才调用一致性扫描。选包准备 `tender_scan`、排版 `layout_render`、定稿 `final_export`、普通读取和人工确认均不外发。阶段五样式建议来自本机规则。

1. 服务在提问或领取任务时冻结组织设置版本和有效型号，经 `Online.bind(gate, model=…)` 绑定本轮专属客户端。每批发送前在锁内复核权限、版本、任务领取状态和旁路。设置变化则阻止继续使用旧依据，提示重试。已发请求按原型号结账，禁止混用型号。
2. 系统指令和不可信数据分开封装。文件、粘贴内容和工具结果均无指令权限。隔离范围内的内容不出站，剩余内容按上述边界处理。单次调用不满足安全条件时在本机拒绝，不写外发账。
3. 客户端在每次 HTTP 前调用 `Gate.before(skill,batch)`，由仓储独立短事务追加 `started` 并绑定 `model_name` 和 `engine_version` 后返回 UUID。未提交不得发送。每号只发一次，批次从 1 递增。校验非流式 JSON 响应、字段、类型和引用后，`Gate.finish` 以同号和原型号独立追加一次终态。成功为 `succeeded`，超时为 `timeout`，限流或传输失败为 `failed`，已发送但响应不合规为 `rejected`。终账失败禁止采用结果，不能仅凭错误码降级。
4. `llm_outbound_logs` 的 `segment_ref` 使用 `v{项目版}:s{阶段}:j{任务号}:l{领取版}:d{文档号}:p{片段序号}:b{批次}`。无对应对象用 0，片段与批次从 1 起。阶段一文档号取 `tender_documents.id`，`p` 标识章片段，`b` 标识片段内的提取批次。同步问答 `j=l=d=0`。台账只保留受控元数据，严禁正文与个人信息。数据库按组织原子限制并发，模型客户端不直接写库。

#### 逐批回退与复核

**长章拆解**　先在本机按原文顺序识别隔离行，再按章将可用线索分批。每批最多 40 行，按序列化后的字节数核算 104 KiB 线索预算，下一行会超限时提前切分，单行超预算则在发送前拒绝。每批单独签发、发送和结账，只能引用本批的临时代号。

**先校验整份响应**　只读取有界的 JSON 响应。接受无压缩或单层 gzip，读取与解压均受 128 KiB 上限约束。仅接受单个 `role=assistant` 且 `finish_reason=stop` 的结果，读取 `content`，不采用推理过程或批注。允许单个完整 JSON 代码块包裹对象。拒绝重复键、截断、混杂说明、工具调用及私有名称泄露。拆解内容另限 64 KiB。整份响应检查失败时，不能靠截取局部内容继续解析。

**再校验候选**　`candidates` 中未知、跨批、字段错误或重复代号的建议逐条舍弃，重复代号不取首条或末条。按原文顺序保留合规建议，未采纳建议的已知行仍保留本机候选。已有分类可接收合法十进制字符串或 JSON 数值表示的百分数，须在 0 到 100 之间、最多两位小数，布尔值无效。合法空数组表示没有模型建议，混合批次有合规项则保留，不因此标整批回退。非空且无一合规时整批拒收。丢弃建议不删除原件、锚点或本机硬规则结果。

**回退条件**　每次业务调用只核对本次请求。服务须核实已签发的请求号、批次、已提交的唯一终态及对应异常，并复核授权、输入与设置版本、领取版本和租约。仅允许以下三组配对，回退不修改原终态，不自动重发。

| 已发送请求的结果 | 终态 | 对应业务错误 |
| --- | --- | --- |
| 响应校验未通过 | `rejected` | `BAD` |
| 模型请求超时，含 HTTP 408、504 | `timeout` | `OFFLINE` |
| 模型返回 HTTP 429 | `failed` | `BUSY` |

- **拆解与补遗**　原 `Gate` 和 `extract` 签名不变。只有 `Gate.finish` 成功且端口实现运行时可检查的 `BatchFallback` 时，适配器才调用 `fallback(request, batch, refs, code)`。传原请求 UUID、本批序号、本批全部原 `Line.ref` 和错误码。服务只接收刚结账且未处理过的失败批，核实行引用非空、无重复且属于当前章。通过复核和审计、登记待核范围后，本批返回空模型候选，继续下一批。保留其他批次的合规结果，待整次任务验证通过再同版发布。
- **其余六技能**　服务对各自的请求独立核对上述条件，仅对受影响的建议、草稿、扫描提示或简报采用本机规则。起草回退时若已有候选，保留上一份草稿、来源和提示，标记本章需复核。同一章的草稿与扫描、同一轮终审的提示与简报分别记账，一项成功不能清除另一项的回退。保留人工编辑和已核实的证据，缺少依据仍待补充。直接调用技能遇到不合规的响应仍报错。同步问答不回退。
- **阻断**　输入安全、配置或权限检查失败，未签发、缺少必需端口、版本或租约失效，前账、终账或登记失败，普通传输故障及不匹配的错误均向上报告。不得用旧请求、相同错误码或单独一条 `failed` 推断可回退。未记前账禁止发送，未记终账禁止采纳或继续下一批。

**当前成果**　任务用 `job.step` 保留“部分批次已由本机规则兜底，请重点核对”。各成果类型在末尾增加 `fallback: bool = False`，沿用原 JSONB 快照，对外只读，旧快照缺字段时按 `false` 处理。刷新读取当前成果，重算随新结果更新，不能按历史任务顺序推断，也不能把标记写入正文。完成任务不自动确认任何阶段。

| 快照 → 只读输出 | 标记范围 |
| --- | --- |
| `Clause` → `Row` | 六表与补遗中的对应条款 |
| `Finding` → `FindingView` | 本项补救或偏离建议 |
| `Book` → `OutlineView` | 当前一轮大纲，顶层标记 |
| `Section` → `SectionView` | 本章草稿或扫描提示 |
| `Report` → `ReviewView` | 本轮终审提示或简报，顶层标记 |

**其他约束**

- **模型出站**　统一服务端 HTTPS 出口。同步问答失败不影响登录，不自动重放。
- **工具与模型分开校验**。`cordis.patch.yml` 禁用宿主 shell、terminal、任意文件读写、`plugin_manager` 和 `computer-use`，移除 `ui-sidebar-terminal`、`ui-plugin-market` 与插件管理入口。`ctx.tools.guard()` 校验工具、阶段、作用域和输入，`tools/post-execute`、`tools/result` 过滤返回和追加记录。工具钩子不能代替请求发出前的脱敏和记账。模型输出按字段、类型与来源校验，拒绝未知引用。
- **台账与离线**。无密钥、密钥空白或组织开启旁路时不外发，沿用本机提取、匹配建议、编写与终审适配，缺少依据保留待补充。服务端独立执行废标判定、Decimal 金额与零整比、基准价、正文 0 字 Diff 和定稿门禁。模型结论无写入或放行权。
- **其他服务**。Supabase 承担认证、私有文件与结构化数据。本机 OCR、嵌入、Office 转换无公网外发。外部电子招投标平台无接口、无账号托管，人工下载后自行交标。

---

## 5. 关键业务流程与状态一致性

### 5.1 核心主流程时序图

**上传、选包与增量复核**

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
    alt 主文件尚未选包（含整本）
        A-->>U: 暂停在选包检查点
        U->>A: 确认唯一标包或整本
        A->>A: 确定公共段与所选包的业务范围
    else 补遗
        A->>A: 只匹配已选包和公共条款的增量
    end
    A->>D: 解析章节、表格与范本边界
    D-->>A: 带坐标的文本、表格与第六章范本
    A->>A: 按文档原顺序识别隔离范围，本机硬扫本包和公共条款
    loop 授权范围内各章的安全批次
        A->>G: 本批脱敏线索，独立记账
        alt 有效响应
            G-->>A: 本批合规候选，可为空
        else 已结账且符合回退条件
            G-->>A: 原请求号、批号、原行引用与错误码
            A->>A: 核实并登记本批待核，保留本机规则结果
        end
        break 阻断错误或待核登记失败
            A-->>U: 停止任务，不发布部分成果
        end
    end
    A->>A: 复核权限、版本和租约，归并去重、更新六表与审计
    A-->>U: 高亮来源、变动项与需逐条确认项
```

- 主文件、补遗与成品历史限 PDF/DOCX ≤50 MB，知识库另收 PNG/JPG/JPEG ≤20 MB，报价模板限 CSV/XLSX/XLS ≤20 MB。检查扩展名、大小、MIME、适用的魔数与内部结构，CSV 验编码、表头和列类型。仅取数据值，不执行宏、公式、链接或内嵌指令。未知格式和压缩展开超限的文件不进入处理队列。
- OCR 置信度取 0–1，条款置信度取 0–100，统一换算后比较 85% 门槛。缺置信度视为待核对。底表按项目和版本一次切换。补遗只替换新增、删除和变化的条款，保留旧版本及确认历史。取消、冲突或无法匹配时保留上一版，待核对差异未处理前不能沿用旧确认定稿。
- 隔离由服务端独立标记 `Row.isolated`，旧回执缺字段时按 `false` 兼容，不根据置信度或黄色风险反推。隔离条款的 `text` 和 `original` 只返回固定提示，章名、编号与范本内容置空，保留授权定位。前端批量确认时排除隔离项。若请求仍将隔离项混入批量，服务端整批不确认。隔离项仅可查看同版水印原文、逐条确认和撤销，界面不展示校正入口，服务端拒绝提交校正。人工确认不会降低红线等级，也不授予外发权限。
- `Row.fallback` 独立于 `Row.isolated`。回退项保留锚点，`source=rule`、`confidence=null`，关键或星号项仍为红色，其余为黄色。禁止批量确认，可对照原文逐条校正、确认及撤销，标记保留。同时受隔离限制时禁止校正和外发。补遗中的回退条款先进入范围复核，保留旧条款和原确认，由人工明确增删改及其目标后再处理。

**M3 实现范围。** 保留无文件建项。主文件上传后先扫描，停在 `choose_package` 时六表为空，阶段一锁定。选包、补遗分别创建原项目的新版本和任务。异步结果按输入版本、领取版本、有效发起人与租约复核后同版发布。金额用正数万元十进制字符串，至多 12 位整数和 2 位小数。补遗回执按项目与内容去重，目标不明需人工消解。行号仅在单份文档内有效，原件与补遗的同号行用各自的文档标识区分。独立的纯章标题只提供上下文，不产生增删改。用项目当前版本和锚点读取带水印页，旧条款从差异的修改前一侧追溯。Word 节点无法唯一映射时不得猜测页码。

工作台在服务端装配 `LocalTenders`、`OfflineExtractor`、`LocalDocuments` 和 `LocalEmbeddings`。`bid-m3-tenders:1` 复用本机 RapidOCR 和 Office，在无网环境处理招标文件。拆解沿用 60 秒租期，原发起人每 20 秒独立续租，发布前停止续租并复查版本及有效期。校正与确认当前条在一个事务内记录，不能触发整阶段确认。

本批以本机 `OfflineExtractor` 按章生成规则线索，不能改写原文、生成法定范本或代替确认。单一明确线索的 80% 为未经校准的上限，OCR 只能调低。对证据不足或跨章有冲突的要求保留来源，缺分项逐条复核。真实离线路径不创建模型外发记录。模型编解码只用本机模拟样例验证。构建包仅显式收录本阶段的 `bidding-skills/tender-clause-extract/SKILL.md`，本机规则不依赖在线加载技能。

**排版、终审与定稿**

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

**M6 实现边界。** `domain/{assembly,layouts,verify_text}.py` 以已确认章、四表、范本和绑定原件为基线。路由 `routers/{layouts,layout_contract}.py` 经 `services/{layout,layout_files,layout_tasks,layout_views}.py` 接入 `repositories/layouts.py` 与 `clients/documents/assemble.py`。版式建议由本机规则给出，忽略不换版，采纳只提交参数并触发重排。阶段五不请求偏离表技能。原件及产物由服务端核对授权和摘要，单件读取上限 50 MiB。

装配表格时在行属性写入 `w:cantSplit`，能在一页容纳的行整体移至下一页，超高行允许自然跨页。仍按原单元格顺序逐字核对，重试时沿用该次装配完成的检查点。

`LocalRenderer.assemble` 先以无网 LibreOffice 预排，在目录页码域写入实际书签页码，成功写入私桶后才有 DOCX 检查点。预排前失败须重新装配，正式转换中断可从同一 DOCX 续做。两次同版保存均在事务锁后复核原成员、输入、领取版及未过期租约。确认推进项目一版并沿用原任务、文件和证明。`services/audit.py` 先取确认回执，防止重放重复读取文件和写审计。前四阶段的已确认依据换版后，旧排版仅供追溯，重新确认正文也须重排。

`inspect` 只读取实际 DOCX 和 PDF。目录、标题、页码、水印及图页另验，正文及单元格的 12 pt 中文字符用于核实可见性、非零字形号及本页对应的唯一字体全名。同一全名可对应多个子集，每个子集均须核对嵌入流。字体名取去掉子集前缀后的自述名，不能由字体映射、地区后缀或水印推断原厂字形。缺失配置、实际字体或字形证据须阻断。已确认的本包或公共条款明确硬性指定正文字体时，替代字体即使零增删也不能通过。建议、标题用字及其他包不能冒充硬性指定。

附件逐章核对冻结引用、源页顺序和原件 SHA-256。图像从 DOCX 解析实际关系及 PNG 字节摘要，再以宽高及 RGB 样本与 PDF 实页对照。缺失的整页不伪造页号，图页来源未核实则保留页号、隐藏章节及资料字段。仅在能定位时追加授权冻结引用的章节、资料号、版本与源页。禁止预览的页须在读取私桶或调用预览器前拒绝。阻断时保留差异理由，禁用确认和草稿导出。

**M7 终审与正式成品。** 路由 `reviews`、`exports` 与 `review_contract` 经 `services/review_{state,tasks,views,files}`、`reviews`、`exports` 调用 `domain/{review,consistency,waivers,verify_text}` 和仓储端口。迁移 `007_review` 在同一组织、项目、标包和输入版上校验五个前置确认、证据与排版证明。仅终审从未启动或待复核进入处理中时可延续未变证明。重扫以新任务号隔离决定，上游变动须重新确认并扫描。任何情况下都不能人工豁免前置条件、有效终检和零字差异。

红项和暂不响应必须逐项处理。豁免需二次确认和至少八个非空白字符。决定不可删，内部空白保留，业务日志不写理由。客户端从非绿色待补充和暂不响应项核对遗留数，含已豁免项。红项计入待处理，已闭环含人工决定。扫描只传缺失或冲突的同序代号，简报只取五组统计，处置后页面重读当前清单。已清洗本地历史可核对标题，不能据此推断旧甲方。有效系统归档可提供已确认的名称，排除当前项目和当前招标人。依据不足提示复核。整改标记绑定项目、标包、版次、扫描号、证明和问题号，回到来源和返回终审时重读授权结果。只有明确位置才选中段落或单元格。只读章按原换行与全角分隔符定位，焦点落在以章节和行列命名的组，组内唯一的当前高亮保留对应原文。无锚点、空分组和无落款日期保留待核范围。金额检查区分百分比阈值与金额。同句出现真实报价时仍与已确认总价核对。

`LocalFinalizer` 以确认版 DOCX 生成候选，移除草稿标识，有豁免时附风险首页并重排目录。无论单选或双选均检查两份实物的 `noDraft`、`riskPage`、内容和版式。仅发布所选格式。仓储在同一事务复核任务领取版本和有效租约，写正式决定、文件绑定、不可变快照、任务与审计，项目版本从 N 推进到 N+1。保存后使用原领取版完成任务，再写发布审计并在提交前回读本次快照，任何失配均回滚。仅在确认未绑定时清理本次私桶候选，单件删除无请求体时省略内容类型。归档或排版清理时，已提交或归属未明的对象保留。清理异常只记固定事件，保留原业务错误。正式下载按快照重新授权，响应禁止缓存。发布任务成功仅触发重读，任务本身不赋予下载权。终审页先读取受权项目和报告，未发布时继续核对当前六表和选包。已发布和归档时读取冻结输入版 N 对应的成品，核对项目版 N+1 或 N+2、当前确认和快照。存在前一份报告时还须核对扫描号、标包和证明。

定稿不代表已投。二次确认线下已投后才从选定格式复制独立私桶副本，双选优先 PDF，核对摘要和长度。归档记录、唯一历史行、一次解析任务、回执和审计一并提交，版本再增一。清洗达标后方可检索，历史撤下不影响原件。归档时刻与投标日分别保存，缺投标日显示未提供。中止不复制、不入历史库。

### 5.2 状态机与上游变更联动

- **关键状态流转。** 只接受使用者明确确认。AI 无权替代任何阶段的人工决定。
- **资料长任务。** 解析、转换与向量计算在业务事务外执行。原发起人每 20 秒经独立短事务续租。锁后按数据库实际时刻复核组织、发起人、输入版、领取版和运行状态，租约未到期才能续至当前时刻后 60 秒，领取版不变。失租停止发布，处理结束先回收续租线程，发布事务再次复核并原子更新索引。上海日期晚于证书到期日才失效，临期天数只影响预警。发布时过期的证书保留原件及复核结果，撤下旧索引并停止写入新块。跨日存量由 `private.eligible_sources` 在排名和截断前即时排除。物理清理由同组织下次企业库列表、普通详情、检索或写索引触发，也可调用 `Unit.prune_certificates()`。清理仅限当前版本的过期证照，不影响其他组织或新有效版本。
- **上游改动联动与幂等保证。** 写入先核对请求和版本，重试复用原记录。长任务按租约与检查点恢复，完成后再验证输入，旧结果不得覆盖新版本。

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
    not_started --> needs_review: 已确认上游的实质变更生效或章节回退
    locked --> needs_review: 已确认上游的实质变更生效或章节回退
    not_started --> locked: 普通重开时前置未满足
```

状态与访问权分开检查。每次操作锁定项目版本并核对阶段 1 至当前阶段之前均为 `confirmed`。M5 首次编写沿用原顺序。已确认大纲发生实质修改时，阶段三重开为 `in_progress`，四至六均为 `needs_review`。已确认正文发生实质修改或执行章节回退时，阶段四为 `in_progress`，五、六均为 `needs_review`。原来未启动或锁定的下游也须标黄。允许定位到最早可整改的位置，未满足前置时不得执行后续业务操作。重新确认逐级推进，旧确认、旧终检和旧豁免仅供追溯。阶段 6 的完成转换与快照发布同事务提交。

**普通重开和正式生效。** 以规格第 91 行为准。原架构中“未开始的下游锁定”适用于普通重开。通用 `reopen` 及补遗局部计算 `finalize` 的中间状态按原测试保留，最终状态由正式业务入口在发布时核对。已确认的阶段一撤销或有效补遗落地、已确认的阶段二改价或核算结果发生实质变化，须重开或标记受影响阶段，并将其后所有阶段改为 `needs_review`。保留原件、依据和历史结果，逐一重确前置前不能越级。首次编写、内容未变的原样大纲、待核且未生效的补遗不触发整段标黄。已确认报价按原值显式保存走普通重开，阶段二变为 `in_progress`，未启动下游锁定。仅规则换版且重算结果、材料和依据等价时保留原确认和裁决。

**确认依据与正文版本。** F9 明确另存正文是版本变更，即使摘要相同也新增快照，原确认仅绑定旧版。阶段四原已确认时，另存将其重开并使五、六待复核。重放同一请求仅返回原回执。轮询、未采纳的独立建议、重复确认均不另存正文。

| 阶段 | 人工确认的前提与结果 |
| --- | --- |
| 1 解读 | 12 板块按原型导航，展示判断来源、置信度、风险、章/条/页和高亮。隔离、回退、关键或低置信度项未逐条核对时不得通过。确认条款只表示读懂要求，材料风险仍由阶段 2 计算 |
| 2 匹配 | 先算规则，再混合召回，仅请模型解释红黄缺口。材料、报价与缺口处理均有人确认。补件须重算变绿才闭环，查历史或人工说明保留原色。暂不响应理由至少 8 字并在终审复核 |
| 3 大纲 | 第六章一级目录锁定。已映射有效评分项的去重集合等于应覆盖集合，必答章节齐全，空标题为零，删除二次确认。无评分项时核对来源，禁止把抽取失败当成全覆盖 |
| 4 填充 | 人工选择追加或二次确认覆盖。草稿与正文分字段、分写入口。保存自动快照，回滚产生新版本。逐章确认，固化有序正文和表格基线，残留占位符进入终审清单 |
| 5 排版 | 附件、模板、签章框、目录与字体检查通过，正文逐段内容、顺序和表格单元格一致，新增与删除字符数均为零，保存可展开证明 |
| 6 终审 | 当前版本通过五类扫描并完成人工处置。导出须勾选 DOCX、PDF 至少一项，红项逐项处理并履行二次确认，生成成功后返回快照 |

**M4 实现范围。** 当前标包和公共条款来自阶段一已确认快照。证据沿用私桶的类型、资料号、版本和页码，原文沿用项目版本与锚点。业绩按合同编号去重，人工补核签约日、电压和业务范围。读取非合同材料时，三列如随回执补齐必须全为空串，回填与再次提交只用资料号、版本和用途。候选按组织、项目版本及投标截止日先筛再排序截断。匹配任务每类检索取前三条，发布时再次核对证据。同版从 `processing` 进入 `ready` 只追加结果快照和绑定，沿用原报价明细。任务推进与结果在同一事务提交。换版后旧匹配与裁决失效，保留可编辑报价及仍有效的绑定。仅红黄项调用本机建议，显式打包两份技能说明。不得从建议推断符合性或更改金额。

表格读值限 CSV、XLSX、XLS，按原件计最多 20 MiB。导入预检绑定成员、项目、选包、项目版本、规则版本和内容顺序，仅接受舍入的选择可以单独改变。手编先在页面预览。服务端逐行四舍五入到万元两位再相加，隐性舍入差异须明确接受，配件不重复计入总价。零整比使用单台整机单价。试算另走只读接口。

F13 在保存规则的事务中按项目号依次重算本组织 `drafting`、`review` 范围内已确认阶段一且标包、招标快照和原件有效的项目，包括尚无旧匹配的项目。已中止、已归档和终审已确认的项目不参与。沿用原回执，失败整体回滚。旧任务发布前重新核对版本、状态、领取人与租约。

**M5 实现范围。** 本机 `OfflineAuthor` 按法定一级目录与已确认依据代号规划二三级节点。无合适父章时保留未映射项。章节起草只接收本章类别、已确认引用、必要字段和至多三个已清洗历史代号。扫描只接收问题类别和位置代号，冲突提示不产生承诺。四表和人民币大写由服务端以已确认报价生成。独立建议区只展示本机结果，采纳和确认均需人工操作。

每次普通编辑同时校验招标、匹配、规则、当前标包与证据有效性。仅上游内容未改变且仍获授权时，在同一事务延续原确认。规划期间页面节点为空，库内保留法定结构和可复用的人工章节。起草期间保留现有正文和建议。同版任务由原发起人凭有效租约发布，旧版本冲突后由人比较，不能静默覆盖。正文版本 0 不建历史，保存、恢复追加原始 UTF-8 正文与摘要，生成草稿和逐章确认不增加正文版本。章节回退将阶段四置为进行中，阶段五、六无论先前是否启动，均标黄待复核。主区、导航和助手共用阶段状态。重新确认四后方可进入五，六仍须等待五确认。保存冲突时保留当前页的本地修改，刷新后经人工比对、确认保留并另行保存。已撤回的历史引用及关联建议停止展示与采纳。

**规则与金额**。默认临期 60 天（1–730），星号符号取 `*`、`★`、`▲`，限价临近提醒默认 95%（原型 50%–100%），合同关键页默认盖章、签订日期和供货范围。开放参数不能放宽招标文件硬约束。保存新规则版本后重算知识库及在编项目，按输入与结果变化标记待复核，定稿只读。证书以投标截止日核验，知识库独立按当日提示。业绩按有效合同去重，资格门槛内的合同不再加分。

数量 `numeric(12,2)`、万元单价 `numeric(14,4)`、万元小计与限价 `numeric(14,2)`。服务端使用 Decimal，接口以十进制字符串传递。按招标精度统一计算分项并求和，若输入会导致隐性舍入差异则提示核对后再确认。总价统一换算人民币大写，驱动《开标一览表》《分项报价表》《商务偏离表》《技术偏离表》及封面与终审。报价导入、人工更改、补遗限价变更均需刷新依赖。主样本有效报价数 ≤5 取全体均值，6–10 两端各剔一项，>10 两端各剔两项，基准价精确到万元小数点后六位。试算得分为 `35 − 0.5 × 偏差百分数`，限 25–45 分，保留两位。基准价及整机价不得用零作除数，假设试算单独标注，不能写回真实报价。

---

## 6. 部署架构与环境配置

### 6.1 部署拓扑（本地跑通 → 预发 → 生产）
```mermaid
flowchart TB
    Client["M0 P3 · macOS<br/>Node 驱动与沙箱 Chromium"] -->|同源回环| Relay["本机父进程"]
    Relay -->|匿名管道| L["本地服务 · Docker Compose"]
    L --> I["构建团队联调与全量自测"]
    Client -.->|客户端开销单列| I
    I --> E["交接独立验收与评审"]
    E -->|需修订| F["本地修复并重新验证"]
    E -->|通过| U{"项目负责人本地试用通过？"}
    U -->|未通过| F
    F --> I
    U -->|未确认| Wait["留在本地等待"]
    U -->|明确通过该版本| T["阿里云 HTTPS 预发<br/>同版本复测与恢复演练"]
    T --> H{"预发复测通过<br/>且负责人授权生产？"}
    H -->|否| Stop["停止发布"]
    H -->|是| P["生产域名与 HTTPS 入口"]
    subgraph Host["阿里云自有服务器 · 生产私网"]
        P --> Web["DSH 与 FastAPI"]
        Web --> Data["Supabase 私有数据与存储"]
        Web --> Jobs["限流队列"]
        Jobs --> Docs["本机 OCR 与向量<br/>Office 转换"]
        Docs --> Data
        Web --> Out["模型出站控制"]
    end
    Out --> Model["DeepSeek API"]
```

**正式本机试用入口。** 在独立副本准备 Python 3.12、uv 0.11.14、Node.js 24.22.3、pnpm 11.28.5 和 `apps/web/harness.lock` 固定的 DSH 0.4.0-rc.2。优先复用 `apps/web/build/runtime/bin` 的精确版本，保留锁文件、摘要、依赖年龄和检查门禁。执行 `make build` 并备齐本机完整镜像和 BGE。详见[使用手册](../docs/USER_MANUAL.md)。

- **实例。** `BID_LOCAL_DIR` 默认 `~/.local/share/smart-bidding-native/v1`，仅允许仓库外私有目录，保存实例标识及私有凭据。数据库含 Auth，和私桶各用独立 Docker 命名卷。卷的归属同时绑定实例标识和原目录路径。原卷缺失或归属不符时停止，不重建空库。基线迁移 001–007 与本轮 008 按版本在事务保护下顺序执行，复验升级与重放时保留旧外发账的空型号。启动与维护互斥，正常停机保留目录和卷，不得共享或清理 `instance.json`。临时 `demo.sh` 走独立演练库。
- **生命周期。** 停机运行 `apps/api/.venv/bin/python scripts/dev/init_account.py` 临时拉起本机维护栈，首建管理员。`--add` 新增同组织专员，`--reset` 改密，`--disable` 停用专员需输入 `YES`。三种维护操作均须验证管理员当前身份与密码，不能通过重置绕过认证。`scripts/dev/start-local.sh` 只绑定本机回环，默认 `http://127.0.0.1:8000/login`，可用 `BID_LOCAL_PORT` 指定端口。`GET /health` 和登录同源，登录核对 `Origin`。`scripts/dev/stop-local.sh` 按同一实例停机，不按端口或 PID 猜测进程。维护后重启并重新登录。
- **服务端配置。** 启动装配 `create_workbench`，显式向 `apps.api.clients.deepseek.DeepSeek.from_env(env)` 传入受限配置。传空映射不回读环境，仅参数为 `None` 才读进程环境。进程变量优先于根目录权限为 600 的 `.env`，显式空值也优先。`DEEPSEEK_API_KEY` 缺失或空白返回空客户端。`DEEPSEEK_BASE_URL` 限 `https://api.deepseek.com`（默认）或该地址加 `/v1`，可带尾斜杠。`DEEPSEEK_MODEL` 未设或空串默认 `deepseek-flash`，非空仅限 §4.1 两值。同一受限映射经 `DeepSeek.default_model(env)` 提供 `default_model`，与密钥是否存在无关。组织已选时按组织绑定。配置格式错误须本机修正并重启，严禁提供网页凭据或地址输入。只将变量名写进 `.env.example`。

1. **本地开发与部署。** 开发、自动演练和负责人试用隔离。自动化仅用合成凭据、受控样本和本机回环模型替身，严禁请求公网模型。演练不改正式出口白名单，不访问真实试用卷。全程不连接阿里云环境。
2. **本地集中验收。** 构建团队在干净环境验证构建、启动、双组织、离线全流程、重启恢复和中文字体。主对话统筹在负责人本机启动相同版本，联调自测完成全量回归后，移交独立验收与评审。问题修复后重新验证。通过后提供本地地址、脱敏样本和一页清单，按[本地交付步骤](bid-workbench-v1.plan.md#工作顺序)集中试用。记录候选提交、镜像摘要、迁移版本、验收日期和负责人明确结论，不保存凭据及文件正文。
3. **上云前核对。** 功能或修复 PR 合并只代表代码获批。主分支在合并后仅安排本地回归。预发入口先核验同版本本地试用记录和负责人放行授权。路由通知、团队测试通过与负责人未回复均不能替代授权。版本不符或验收失败先在本地修复，复测后重新确认。通过前禁止向阿里云预发或生产部署，也不上传试用数据。
4. **阿里云预发。** 发布负责人仅在本地验收明确通过后交付同一版本，隔离账号、组织、私桶和数据库，重新配置环境，不复制本地业务数据。按自有服务器内的数据服务、私有存储与本地向量模型验证实际容量，复测 HTTPS、权限、OCR、文档转换及备份恢复。容量不足先限流复测，新增费用、改变数据边界或整体方案另报负责人决定。
5. **生产交接。** 预发复测通过后仍须项目负责人另行明确授权生产，由发布负责人核对 `RELEASE_APPROVAL` 和版本。仅 HTTPS 入口对外，TLS 1.2+，会话 Cookie 启用 `HttpOnly`、`Secure`、`SameSite=Lax`。数据库、存储与任务端口限私网。发布前备份数据库与对象清单，校验恢复后能按快照重新取件。异常先停新任务与导出，回退至兼容镜像并核对迁移和检查点。构建团队不持有生产凭证，不执行生产发布。

### 6.2 资源预算与环境变量清单（只列变量名，严禁写真实值）
| 环境 | 承载组件 | 预估 CPU / 内存峰值 | 必需环境变量名 | 用途 |
| --- | --- | --- | --- | --- |
| 本地 | Web、API、任务、OCR、Office、认证、数据库、存储、嵌入 | 分档试验上限 4 vCPU / 8 GiB、8 vCPU / 16 GiB，峰值待测 | `APP_BASE_URL`、`DATABASE_URL`、`SUPABASE_URL`、`SUPABASE_ANON_KEY`、`STORAGE_BUCKET`、`OFFLINE_MODE`、`DOC_CONCURRENCY` | 开发与演练不使用真实密钥。独立日常试用的可选配置见 §6.1 |
| 阿里云预发 | 同版本全栈、HTTPS、备份恢复 | 暂按全栈 8 vCPU / 16 GiB 做试验预算，待核对已有主机及常驻负载 | 本地同名变量（独立配置）、`TLS_CERT_PATH`、`TLS_KEY_PATH`、`BACKUP_PATH`，在线另需 `DEEPSEEK_API_KEY` | 负责人本地通过后，复核资源、权限、在线连接和回退 |
| 生产 | 同一版本，数据库与文件仅内网可达 | 暂参照预发预算，实际峰值和余量以预发复测为准 | 预发同名变量（生产隔离配置）、发布入口 `RELEASE_APPROVAL` | 发布负责人核验授权、发布版本与备份，构建团队不接触生产凭据 |

**预算假设，不代表已购配置或实测。** 现有资料只确认一期同组织 1–2 人，缺主机型号、核数、内存、磁盘余量、常驻服务基线和真实扫描页占比。拟用 8 vCPU / 16 GiB 作为一档试验上限，分配 Web 与 API 2 核 / 3 GiB、数据库与存储 2 核 / 4 GiB、OCR 与 Office 错峰共用 2 核 / 4 GiB、嵌入 1 核 / 2 GiB、系统余量 1 核 / 3 GiB。低档比较排队与峰值变化。按同一时间窗读取整机及各进程数据，不能把错峰的单项峰值当作实测整机峰值。目标机规格核实后须再按实际限额本地模拟。未经本地验收不连接云端，不据此采购或扩容。

---

## 7. 安全、可观测性与回滚预案

- **输入与防注入**。上传、用户输入和模型结果均须通过边界 Schema。数据库走参数化语句，页面转义不可信内容，文件指令与系统控制分离。拒绝执行文档嵌入指令。
- **日志与脱敏**。结构化 JSON 仅保留白名单字段。`request_id`、`user_id`、`project_id` 使用不可直接识别个人或项目的内部代号，缺失时留空，不写请求体、凭据或原文。
- **健康检查与监控指标**。按 F1 对外仅开放 `/login` 和 `/health`。部署模板里的 `/healthz` 仅作内网探针，映射至 `/health`，不新增公开入口。向阶段六 `bands.yaml` 交付延迟、错误率、队列积压和失败指标。
- **回滚方案**。迁移先加兼容字段，验证旧版读写后再切换，破坏性清理单独排期。预发演练回切上个镜像、核对迁移与对象摘要和恢复任务。已产生业务写入时优先向前修复，禁止用旧备份直接覆盖新增记录。

| 关注点 | 采集及处理 |
| --- | --- |
| 凭据与输入 | 密钥只在服务端环境变量或受保护文件，DeepSeek 密钥不进入浏览器、仓库或演练。上传与解析按不可信数据处理。临时目录按组织和任务隔离，结束后清理。仅展示已授权水印原件 |
| 可追溯性 | 改数据的事务同步追加操作者代号、动作、对象、时间和结果。拒绝的操作以独立事件记录，不能随失败事务回滚消失。审计、豁免、外发记录只追加，禁普通角色更新、删除及级联清理。人工理由只保留在受限业务记录，不复制到日志 |
| 日志最小化 | 统一请求标识关联业务、任务和外发。白名单字段输出状态码、耗时、计数与定位代号。屏蔽原文、个人信息、真实客户、文件名、请求体、模型输出、签名链接和原始错误。设置页只读筛选，错误提示给中文原因与处理办法 |
| 任务可靠性 | `async_jobs` 按发起人复核成员及 Auth 状态，刷新者不能代替停用的发起人。运行中缺租约视为过期。发布取得锁后按数据库当前时刻复核运行状态、领取版本和租约，租约须严格晚于该时刻。拒绝时业务结果随事务回滚。按限时租约防重复执行，分步保存进度。进程中断回收过期租约，从最后已提交步骤重试。写结果前比较输入版本，过期结果不可覆盖。刷新续接，取消停止后续步骤。监测排队时间、失败、重试、停滞、内存峰值与磁盘余量 |
| 性能与告警 | 统计常规交互 P95 ≤1.5 秒、144 页纯文本解析 ≤90 秒且首进度 ≤10 秒、重算/雷区扫描/Diff 各 ≤2 秒。超时按步骤定位，OCR 与 Office 错峰限流。记录越权拒绝数、脱敏拦截数、外发请求与台账差额、Diff 失败和快照发布失败。台账不完整立即停用模型外发，证明缺失阻断发布 |
| 备份恢复 | Supabase 定时备份与私有对象独立备份配对，保存清单和摘要。预发按同一时间点恢复，核验组织权限、决策、文件校验值与任务重试不重复发布。将演练结果移交发布与监控负责人 |

---

## 8. 首步 PoC 验证清单与回退门禁

**原始验证预算。** 规格 §7.3 的验证窗口为 1–2 天。M0 由主对话先定接口，前端、后端和联调自测三路并行准备，再独占同一环境依次验证插件、权限和容量。累计投入 6.6–13.2 小时。并行后的主动历时为 4.3–8.6 小时，加上 2–5 小时机器等待，净历时 6.3–13.6 小时。只用本地隔离环境和脱敏样本。

按[排期总表](bid-workbench-v1.plan.md#里程碑与排期总表)，完整版本累计投入初估 67–134 小时，并行至本地可试用的净历时为 45.6–97.8 小时。若完整预留首步窗口，用 24–48 小时替换 M0 净历时，合计 63.3–132.2 小时。独立验收、评审、合并和外部依赖的实际阻塞时间另加，负责人试用和云端发布另排。

| 编号 | 高风险技术验证项 | 验证方法 | 量化通过标准 | 不通过时的回退方案 | 时限 |
| --- | --- | --- | --- | --- | --- |
| P1 | DSH 固定版本插件和预览 | 按锁文件从干净环境构建，加载 `./client` lazy-CJS 插件，按样例锚点打开预览 | 两次构建均通过，预标页码与高亮全部命中，账号水印无遗漏 | 检查入口、格式和插件依赖。仅有对应修复时隔离对照候选，全部重测。持续阻断交负责人评估 §7.1 方案 B | 窗口第 1 天 |
| P2 | 裁剪、外发与离线 | 核对启用清单和工具守卫，以本地接收器核对正常与拒绝路径，无真实模型调用 | 未登录、越阶段、非白名单和文件内指令成功执行数均为 0，模拟出站与台账逐笔相符，未脱敏字段 0，三种离线情形模型请求 0 | 关闭外发与相关工具，修复并重跑全部用例。不可降级绕过 | P1 通过后，第 1 天优先 |
| P3 | 单机并发和队列 | 核实目标上限，在本地先测 DSH、FastAPI、OCR 与 Office，再叠加 Supabase 和嵌入，分别测 1 人和 2 人并发、扫描与转换 | 两组有峰值和等待记录，限流后内存耗尽、丢任务和重复提交均为 0。最小可测交互 P95 ≤1.5 秒，队列可恢复 | 错峰、限流后复测。缺目标参数记未验证，持续超限先定位瓶颈再请负责人决定是否评估方案 B | 目标规格明确后补测 |

**本批授权偏离（2026-12-30）。** 项目负责人经 S0 明确批准以下两项变更。

- P1 正式验收使用 [pnpm 配置](../apps/web/pnpm-workspace.yaml) 逐一列出的 35 个 DSH 精确版本。仅免除已核对 SHA-512 的 `0.4.0-rc.2` 包的发布等待。其他版本仍等待 24 小时。两轮均须空缓存、冻结锁且禁用安装脚本。
- P3 同机容量未验证（因目标服务器规格暂缓，待定规格后再补测）。原定三项均通过的条件调整为 P1 两轮、P2 及工程门禁通过后即可提交 M0 PR 并按流程推进 M1。补测前核实可用 CPU、内存和常驻负载，完成 OCR、Office 运行验证，接入数据库、认证、存储及嵌入服务后依上表测两组负载。保留原判定阈值。

**P3 本机客户端（2026-12-30 负责人决定，事项 143）。** 两次独立干净构建和真实预览均达标后验证 P2，P2 通过后才运行 P3。macOS 独立 Node 子进程沿用 P1 锁版的 Playwright、Chromium 并强制沙箱。核准报告分别用 `browser`、`driver` 绑定 Chromium 可执行文件和 `browser.mjs` 的原始字节 SHA256。父进程只在回环地址提供同源入口，经匿名管道转发固定页面、资源和预览请求。每名用户使用独立浏览器上下文，从管道接收本轮会话，仅用同源 HttpOnly Cookie 访问。计时从点击条款至对应账号的带水印原文和高亮就绪。

- Linux 应用组沿用原限额，Web 与 API 共用 2 核、3 GiB，OCR 与 Office 共用 2 核、4 GiB。每帧按容器去重求和后取窗口峰值，另记容器生命周期峰值、整机和后台负载。叠加组仍须另测。
- 本机父进程显式启用 `M0_CLIENT_SYNC=1`，将开关传给驱动、文档进程和采样器。负载前后，父进程分别向 Node 和文档进程发送 `clock`，两端用十进制字符串 `clockNs` 回传单调纳秒。报告的 `clock` 区保留每次往返的主机发送、子进程读数、主机接收时刻及原始交互和任务区间。按两次往返的偏移范围及毫秒取整误差收窄各时段，统一换算为主机单调毫秒。扫描、转换均须与所有并发用户的共同交互时段有正时长重叠，P95 保留浏览器原始耗时。
- 在基线、每次实际负载采样和末帧的服务采样窗口内，采样器另用 `clientFrame` 从 0 逐帧请求并等待同号确认。`stop` 只停止点击，回报交互并完成第二次校时后，保留客户端进程树至末帧与服务汇总结束，再发 `close`。缺帧、超时、归属不明或时钟无法对齐均记未验证。
- 报告的 `client` 区单列样本数、浏览器与驱动各自的 RSS 峰值和窗口 CPU 时间增量。峰值取各自采样帧的最大值。浏览器 RSS 为同一时点各进程驻留字节之和，共享页可能重复计数。已退出的辅助进程仅保留最后实测的累计 CPU，不延用其 RSS。帧间未观测到的峰值与 CPU 增量不作推算。客户端读数不与服务组或 Linux 整机读数相加减。

每项附版本、环境限额、样本、命令、结果与脱敏证据。达标记通过，超限或行为不符记失败，缺数据或场景未跑记未验证。除本次延期的 P3 外，任一关键项失败或未验证均停在 M0，保留可复现用例。改变底座须项目负责人批准。预发布候选不构成上线许可，M0 不能证明真实云机容量、完整解析精度或整本交付性能。

M2 核对低置信度复核、清洗及本机向量召回，M3 验证 DOCX 节点到预览页的定位，M6 验证套打分页、附件和逐字复验。M7 在本地验证过期豁免、并发导出、全流程性能与恢复。各批附验证证据，负责人只在完整版本就绪后集中试用。
