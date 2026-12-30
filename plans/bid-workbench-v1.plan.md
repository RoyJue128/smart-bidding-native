# Plan: 智能标书工作台第一版（源自 specs/bid-workbench-v1.spec.md，main@60e0382）
作者：S3-构建工程师（只读规划模式产出）｜审批：项目负责人｜状态：草稿

<!-- 标准：一个没看过这段对话的工程师，光凭这份计划就能完成实现。 -->

## 会变动的文件

本 PR 仅新增本文件 `plans/bid-workbench-v1.plan.md` 和 [技术架构](bid-workbench-v1.architecture.md)（`plans/bid-workbench-v1.architecture.md`）。基线为 [意图](../intent/bid-workbench-v1.md)、[获批规格](../specs/bid-workbench-v1.spec.md) 与 [交互原型](../specs/prototypes/bid-workbench-v1/index.html)。一期权限按规格 §10 的第 7、10 项执行，同组织内部成员共用，跨组织始终隔离。

**两份文档经项目负责人批准合入后**，按下表新增文件。`AGENTS.md` 为修改，已有文件后续在所属里程碑增补。表中路径从仓库根开始，花括号记法 `目录/{甲,乙}` 表示该目录下逐一列出的两个文件。

| 里程碑 | 应用、数据和交付文件 | 同批新增测试 |
| --- | --- | --- |
| M0 可行性 | `AGENTS.md`、`compose.yaml`、`.env.example`（只列变量名）、`scripts/dev/{test-app.sh,lint-app.sh,build-app.sh,measure.sh}`、`apps/web/{Dockerfile,package.json,pnpm-lock.yaml,tsconfig.json,harness.lock,cordis.patch.yml}`、`apps/web/src/{index.ts,client.ts,guard.ts,preview.ts}`、`apps/api/{Dockerfile,pyproject.toml,uv.lock,main.py}`、`apps/documents/Dockerfile` | `tests/{conftest.py,test_poc.py,test_guard.py}`、`tests/e2e/poc.spec.ts` |
| M1 登录、项目与流程 | `db/schema/{01_identity.sql,02_projects.sql,03_jobs_audit.sql,04_storage.sql}`、`db/migrations/001_core.sql`、`scripts/dev/init-account.py`、`apps/api/{auth.py,store.py,projects.py,workflow.py,jobs.py,audit.py,settings.py}`、`apps/web/src/{session.ts,shell.ts,theme.css,projects.ts,workspace.ts,settings.ts,assistant.ts}` | `tests/{test_identity.py,test_rls.py,test_workflow.py,test_jobs.py}`、`tests/e2e/shell.spec.ts` |
| M2 资料与历史 | `db/schema/{05_library.sql,06_rules.sql}`、`db/migrations/002_library.sql`、`apps/api/{uploads.py,library.py,history.py,retrieval.py,rules.py}`、`apps/documents/{parse.py,ocr.py,anchors.py,clean_blocks.py}`、`apps/web/src/{upload.ts,library.ts,history.ts,ocr.ts}` | `tests/{test_uploads.py,test_library.py,test_history.py,test_ocr.py,test_retrieval.py}`、`tests/e2e/library.spec.ts` |
| M3 第 0 步及解读 | `db/schema/07_tenders.sql`、`db/migrations/003_tenders.sql`、`apps/api/{tenders.py,addenda.py,skills.py,redaction.py,offline.py}`、`apps/documents/{split.py,templates.py}`、`apps/web/src/{decompose.ts,interpret.ts,addenda.ts}`、`bidding-skills/tender-clause-extract/SKILL.md` | `tests/{test_tenders.py,test_addenda.py,test_anchors.py,test_outbound.py}`、`tests/e2e/interpret.spec.ts` |
| M4 材料与报价 | `db/schema/08_matching.sql`、`db/migrations/004_matching.sql`、`apps/api/{matching.py,pricing.py,import_sheet.py,decisions.py}`、`apps/web/src/{matching.ts,pricing.ts}`、`bidding-skills/{gap-remediation-advisor,deviation-table-draft}/SKILL.md` | `tests/{test_risks.py,test_pricing.py,test_decisions.py,test_rules.py}`、`tests/e2e/matching.spec.ts` |
| M5 大纲与正文 | `db/schema/09_sections.sql`、`db/migrations/005_sections.sql`、`apps/api/{outline.py,sections.py,tables.py}`、`apps/web/src/{outline.ts,sections.ts}`、`bidding-skills/{outline-planner,section-draft-writer,consistency-and-placeholder-scan}/SKILL.md` | `tests/{test_outline.py,test_sections.py,test_tables.py}`、`tests/e2e/authoring.spec.ts` |
| M6 排版 | `db/schema/10_layout.sql`、`db/migrations/006_layout.sql`、`apps/api/layout.py`、`apps/documents/{assemble.py,verify_text.py,render.py}`、`apps/web/src/layout.ts` | `tests/{test_layout.py,test_diff.py,test_render.py}`、`tests/e2e/layout.spec.ts` |
| M7 终审与交付 | `db/schema/11_review.sql`、`db/migrations/007_review.sql`、`apps/api/{review.py,export.py}`、`apps/web/src/review.ts`、`bidding-skills/supervisor-review-brief/SKILL.md`、`scripts/dev/demo.sh` | `tests/{test_review.py,test_export.py,test_offline.py,test_performance.py}`、`tests/e2e/{review.spec.ts,offline.spec.ts,visual.spec.ts}` |

## 工作顺序

每个里程碑单独开一个 PR。用独立 worktree，从最新 `origin/main` 建 `feat/bid-workbench-v1`。上一里程碑获批合并并清理旧 worktree 后，基于更新后的 main 重建同名分支，序号只写在 PR 标题中。每批先写验收测试，再实现并跑全量回归。数据库迁移随声明式 Schema 提交，同批验证空库与上一版本升级。偏离计划同提交更新本文，架构变化同 PR 更新架构文档并说明理由。代码合并后经后续 PR 将架构摘要补入 `AGENTS.md`「目录与架构」，全文保持一页。

### 1. M0 · 先用 1–2 天验证方案 A（F1、F5、F12、F14、F15 的技术前提）

按以下顺序验证，仅做最小闭环。将三项实测、锁定版本、资源规格和复现命令附在 M0 PR，门禁通过才进入 M1。

1. **构建与预览**。锁定[候选提交](bid-workbench-v1.architecture.md#2-技术栈与版本)，干净环境构建两次，验证 `./client` lazy-CJS 自定义插件、从条款跳到 `ui-sidebar-documentpreview` 指定页/框及带水印回显。检查实际导出入口、包清单、锁文件，禁止漂移跟随上游分支。
2. **裁剪与离线**。逐项核对后端实际启用的插件、工具以及可达路由。用本地接收器验证 UI 和工具同一阶段校验，未登录、非白名单、未确认越阶段、文件内指令均被拒绝。模拟出站只允许脱敏字段，每一次有记录，断网、无密钥和主动离线均零模型请求。日志与报错无原文。守卫或记账失败就阻断外发。
3. **单机容量**。按目标机 CPU、内存上限本地限额，预发复测。DSH、FastAPI、本机 OCR、带中文字体的 LibreOffice 同驻，计入本地 Supabase 等常驻开销。先单并发，再叠加两名内部用户操作、扫描与导出，记录各进程及整机内存峰值、队列等待、首个进度、耗时与失败次数。排队限流后须无 OOM、无任务丢失、满足规格 §8 的适用时限。未拿到目标规格仅记本地测量，不宣称容量通过。

把业务 Lint、测试和构建接入 `scripts/dev/` 三个可执行入口，补 `AGENTS.md` 命令。构建或资源阻断时先缩减非必要插件、错峰处理，重测仍失败则带证据提交 §7.1 方案 B 回退评估，交负责人决策。安全边界不可降级。

### 2. M1 · 登录后新建项目并安全续接任务（F1、F2、F5、F12、F14、F15）

接入 Supabase Auth、组织成员、私有存储、五态状态机、审计和持久队列。建号、停用和重置只走受控管理路径。先打通双组织测试，再接入 P0、P1、P4 外框、P5 操作与外发记录和后台任务。项目支持搜索、筛选、六段进度、风险计数、倒计时与切换。接入单一助手的对话/任务区、只读状态与离线提示条，未交付的技能保持不可用。

**验收**：未登录只能访问登录和健康检查。同组织可共享，另一组织无法读取项目、向量、文件或任务。手点、直达 URL、助手都不能越级。刷新、取消、重启再试只生成一次业务结果。后续每次加表和路由都扩充同一套隔离用例。

### 3. M2 · 企业知识库与历史投标书冷启动（F2、F4、F13、F15）

共用上传校验、锚点解析和本机 OCR。P2 按企业信息与证照、资质与检测报告、业绩合同、供应商与产品参数、公共方案与模板分组。低于 85% 的字段标黄，左原件右字段复核，确认才进有效索引。证书默认提前 60 天提示，合同核对盖章、签订日期与供货范围页。P3 实现历史上传、双来源与投标结果筛选、统计、改标记、预览与删除。按章清洗旧甲方、旧项目名与编号、报价、日期，验证后才可检索。P5 先接开放参数与知识库重算。

**验收**：84.99% 与 85% 分界明确，证书过期、临期、缺页可追溯。覆盖、更新和删除须二次确认、写审计，旧索引失效并切走已删详情。历史原件和可复用块分离，清洗存疑的块不能进入召回结果。

### 4. M3 · 新建、选包、拆解和阶段 1 确认（F2、F3、F5、F6、F12、F15）

上传置顶，元数据选填。解析后人工选一个包，保留公共条款，硬扫星号、否决词、金额日期及表格。分章抽取只补候选，按包、来源锚点与约束去重。落项目卡、红线、评分、资格、供货参数和第六章官方范本六张底表。P4 按原型 12 板块展示，点击章/条/页定位高亮。补遗按原版本增量比较，保留差异和旧锚点，重开受影响确认，联动下游。

**验收**：两包数据隔离，原型第二包限价 165 万、报价 148 万仅作交互回归。批量确认限非关键且置信度 ≥85% 的项，红项和低置信度项逐条核对。重复导入同一补遗不重复建条款，过期任务不覆盖新版本。

### 5. M4 · 阶段 2 排雷、报价与四选一（F5、F7、F12–F14）

先用配套样本写「证明」中 F7 表的断言。按废标红线、资格与资质、评分项、技术参数、报价与零整比五组左右对照，规则先算，按组织向量与关键词召回，只有红黄缺口可请求解释。网页和 CSV/XLSX/XLS 共用字段、单位和精度校验，显示行级错误与变更预览，确认后整批入库。补素材后重算，查历史可选清洗块，暂不响应至少 8 字理由并转终审，人工说明只作记录。对价格和取舍逐项留痕。P5 保存参数后按版本重算知识库和进行中项目。

**验收**：离线断言全部通过，绿项零请求。说明或复用历史后红项仍在。超限、规则重算结果变化或上游补件触发相应复核，报价与后续表格同源。重算失败可重试，旧结果不得当作新结果用于定稿。

### 6. M5 · 阶段 3–4 锁定大纲与人工正文（F5、F8、F9、F12）

锁定第六章一级目录。二三级节点可增删、改名、调序、绑定材料及评分项。按去重后的评分项集合计算覆盖，缺项可定位。文字章只取已确认引用与清洗通过的历史块 Top-3，建议流入独立草稿区，人工逐段追加或二次确认覆盖。缺数据写黄色 `【待补充：说明】` 并支持清单跳转。官方范本按字段套打，四种表格由后端渲染。每次保存创建新版本，回滚复制旧内容为新版本，重新逐章确认。

**验收**：漏一评分项、缺必答章或空标题均挡住阶段 4。晚到的建议不覆盖手改正文。并发保存报告冲突，回滚保留旧版并标黄下游。改数量或单价后，表格、大写与总价一致，缺值不能猜填。

### 7. M6 · 阶段 5 排版与逐字复验（F5、F9、F10）

冻结已确认的章节、确定性表格和附件版本。按架构 §5 拼装 DOCX，提供页面、字体、行距、签章位与 A4 三区预览。样式建议只能更改版式。重新抽取成品文本，与阶段 4 基线逐段比对并展示差异位置。草稿二次确认后导出，逐页加「草稿-仅供内部核对」水印。

**验收**：仅换版式正文零差异，篡改一字、调换段序、漏一个表格单元格或缺附件均拦截并定位。改排版参数触发阶段 6 待复核，转换失败可从检查点续跑。

### 8. M7 · 阶段 6 终审、导出与归档（F2、F5、F10–F15）

跑齐五类终检，生成一页简报和待处理、高风险、已闭环、遗留问题四项统计。问题可回跳整改再返回终审。先检查阶段 1–5、Diff、扫描版本和至少一种导出格式。红项须逐条整改或人工填写至少 8 字豁免理由并二次确认。豁免绑定本次问题和版本，导出首页附《未闭环风险自查提示页》。文件、审计和不可变快照均就绪才可下载。完成定稿后支持二次确认归档，区分线下已投与中止弃标。接通无密钥演练和全链路回归。

**验收**：上游变动立即使旧放行失效。重复导出请求不重复生成快照，失败不暴露半成品。DOCX/PDF 单选和双选均验证首页、正文、表格及附件。中止项目退出活跃列表和切换器，不进历史库。提交 S4 验收材料与 S5 部署输入，最终交标由人操作。

## 风险

| 可能损坏的结果 | 发现方式和恢复措施 | 取舍 |
| --- | --- | --- |
| **最高风险在 M0**。插件可构建却无法彻底裁剪，或 OCR 与转 PDF 叠加挤占单机内存 | 干净重建、核对工具清单和模拟出站、限额并发试验。失败停在 M0，保留独立 API 与隔离用例 | 先验证已批 DSH。自研 Next.js 增加对话与预览成本，仅作为待决回退。云 OCR 会让原图外发 |
| 错选包、补遗未生效、规则误调导致错误绿灯 | 保留锚点和输入版本，按包回放差异。找不到唯一映射时标黄人工确认。配置恢复上一有效版本并重算 | 保留关系约束、硬扫与参数白名单。自由公式和纯模型判断无法稳定重放 |
| 原件或历史内容越界，旧甲方混入新标书 | 双组织用例覆盖私桶、下载、检索、任务与助手。清洗失败隔离，撤下索引再重建，外发失败关停模型通道 | 沿用单库和本机处理，避免图数据库双写与未清洗片段共享 |
| 人工正文丢失、报价漂移、格式化吞字 | 章节版本冲突拒写，按旧版重建新快照。逐项重算价格，逐段对比成品，失败保留最后一个通过版本供核对 | 采用版本快照与确定性表格，避免全文自由重写和浮点累计误差 |
| 终审后修改、重试重复归档或误发半成品 | 绑定输入版本与请求标识，发布前再校验，失败产物隔离，旧快照只读。迁移先增后切，预发验证备份恢复，回退应用时保留审计与已定稿文件 | 仅依赖界面禁用按钮或成功提示无法约束并发与重试 |

## 证明

以下均为**实现后的验收目标**。只使用 `sample_data/` 脱敏输入。轻量冒烟用 `tender_sample_01.md` 和 `company_qualifications_sample.json`。主回归用 `tender_sample_02_uav_grid_desensitized.md` 和 `bidder_profile_uav_grid_sample.json`。测试态将同一内容转换为所需文档、图片和表格，产物放临时目录。Markdown 与 JSON 只经测试入口读入，不扩展生产上传白名单。

### F7 主样本逐项断言（M4 起每批离线复跑）

| 输入 | 应观察到的结果 |
| --- | --- |
| 证书与星号条款 | `CERT-004` 到期日 2026-03-01 早于投标截止日 2026-05-06，红。`*1` 数据库未入目录且缺截图、`*3` 缺承诺书与兼容证明，各自红并定位原文 |
| 业绩 | 剔除 `PERF-004`（10 kV）与 `PERF-005`（2022 年）。`PERF-006` 缺供货范围页标黄且不计入。`PERF-001/002/003` 去重后 3 项，前两项基础 1 分，新增一项 0.5 分，合计 **1.5 分**，断言不等于 2.5 |
| 技术 | 750 W > 700 W 与 11 m/s < 12 m/s 两项负偏离标黄，外壳非铝合金扣 2 分 |
| 报价 | 七行合计 230 + 54 + 68 + 18 + 7 + 45 + 40 = **462 万**，不超 488 万。等于限价不判超限，超过立即红。零整比 52.44 / 46.0 = **1.14**，分母为零提示核对 |
| 基准价 | 假设 472 万时，报价 462 万偏差率约 −2.12%，得 **36.06 分**。覆盖等价 35 分、上下界 45/25 分和有效报价数 5、6、10、11 的截尾边界。缺漏项占比达到 15% 判否决 |

### 追溯与验收证据

下列测试名均对应首表中的实际规划路径。每批附失败用例、修复后结果、截图或结构化差异证明，不在 PR 中附业务原文。

| 规格 | 测试与证据 |
| --- | --- |
| F1、F5 | `test_identity.py`、`test_rls.py`、`test_workflow.py`、`shell.spec.ts`。双组织读取/写入/关联/签名下载，停用账号与会话失效，五态转换，UI、URL、API、AI 同判 |
| F2、F4 | `test_uploads.py`、`test_library.py`、`test_ocr.py`、`test_history.py`、`test_retrieval.py`、`library.spec.ts`。五类上传入口边界、双栏复核、双来源过滤、清洗前后召回、系统归档幂等与弃标 |
| F3、F6 | `test_tenders.py`、`test_addenda.py`、`test_anchors.py`、`interpret.spec.ts`。六张表逐表核对，选包、增量复核、原文高亮水印、批量跳过及逐项确认 |
| F7、F13 | `test_risks.py`、`test_pricing.py`、`test_decisions.py`、`test_rules.py`、`matching.spec.ts`。逐行复算上表，导入失败整批不落库，四选一、参数边界、重算与留痕 |
| F8、F9 | `test_outline.py`、`test_sections.py`、`test_tables.py`、`authoring.spec.ts`。重复映射不虚增覆盖率，人工区防覆盖、占位符定位、回滚、四表金额与大写联动 |
| F10 | `test_layout.py`、`test_diff.py`、`test_render.py`、`layout.spec.ts`。保存段落差异计数、原件插入顺序、中文 PDF 预览与草稿水印证据 |
| F11 | `test_review.py`、`test_export.py`、`review.spec.ts`。逐类触发五检与三大雷区，7/8 字边界、二次确认、并发改稿、不可删日志、风险首页与不选格式拦截 |
| F12、F14、F15 | `test_poc.py`、`test_guard.py`、`test_outbound.py`、`test_offline.py`、`test_jobs.py`、`poc.spec.ts`、`offline.spec.ts`。七项技能逐阶段核验，未授权动作被拒，出站与台账逐笔对应，离线零请求跑完六阶段，重启从检查点恢复 |
| §5、§8 | `visual.spec.ts`、`test_performance.py`。对照下述截图矩阵和时间预算，附运行配置、样本页数、重复次数与实测分布 |

- **页面证据**。按原型截 P0 登录、P1 项目与归档、P2 双栏复核、P3 方案块、P4 选包与六表及阶段 1–6、P5 四页签。覆盖 1440×900 和 1280×800、系统/浅色/深色、侧栏 240/58 px、48 px 顶栏、助手收展。用真实数据状态或测试夹具触发空、加载、出错、成功，核对三业务入口、七组文件、唯一主按钮、中文提示、风险图标与文字、无横向溢出。原型四态开关只用于验收对照。
- **性能证据**。在目标限额下分别记录 1、2 人操作，常规交互 P95 ≤1.5 秒。主样本是重构文本，另用同源内容分页生成并核对实际 144 页的可检索 PDF，解析 ≤90 秒，首次进度 ≤10 秒。分别计时确定性合规重算、三大雷区扫描、0 字 Diff，每项 ≤2 秒。OCR 与格式转换另报耗时和内存，不混入纯文本解析。
- **本次规划**。运行 `git diff --check`、`make lint`、`make test` 以及 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch plan/bid-workbench-v1`。只验证文档、制品链与现有治理测试。
- **实施各批**。本地 `docker compose up -d`，运行 `make lint`、`make test`、`make build` 和 `python3 scripts/gates/check_pr.py --base origin/main --head HEAD --branch feat/bid-workbench-v1`。M0 起用 `scripts/dev/measure.sh` 保存脱敏测量结果，M7 用 `scripts/dev/demo.sh` 复演无密钥全流程。业务测试入口必须实际运行已落地的测试，失败不得跳过。PR 原样附验证输出，标注未通过项与偏离。
