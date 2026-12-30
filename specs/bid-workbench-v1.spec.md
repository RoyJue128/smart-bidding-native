# Spec: 智能标书工作台第一版
源自 intent：intent/bid-workbench-v1.md（main@dc605dd）
作者：S2-产品与设计｜审批：项目负责人｜状态：已批准｜日期：2026-12-30
应用的规则：security-compliance、ux-brand-standards（main@dc605dd）

## 1. 要解决的问题
投标团队编制一份中大型项目投标文件通常需要 3–5 天，核心耗时与风险集中在三处：企业资质、合同业绩、供应商参数和历史标书分散在个人本地且格式混杂（PDF、Word、扫描件、图片），每次投标反复翻找核对；标书目录、偏离表与章节正文高度依赖人工拼接，临近交标易返工出错；数百页招标文件中潜藏带 `*` 号的实质性废标条款、资质有效期门槛、业绩年限与不重复计分规则、技术负偏离及最高投标限价（典型场景见 `sample_data/tender_sample_02_uav_grid_desensitized.md` 与 `sample_data/bidder_profile_uav_grid_sample.json`），人工翻核极易漏项导致废标。第一版建设网页端智能标书工作台，在项目创建后先由 AI 与确定性规则深度拆解招标文件，再按六阶段人工确认流水线推进资料匹配、编标起草、整本拼装排版与合规终审，确保每条结论可定位原文核对、排版正文零字篡改、关键取舍与红项豁免全部由人拍板并永久留痕。

## 2. 范围
**本期做：**
- 登录认证与组织级底层隔离：阿里云全站 HTTPS + Supabase Auth 登录墙（无公开注册，管理员受控建号与重置密码）；一期面向 1–2 名内部人员登录后共用本组织项目、历史标书与企业知识库，数据库全表建 `org_id` + RLS 并预留 `owner_user_id`、`role` 与不可删除审计日志。
- 项目空间：聚焦正在编制中的投标项目，支持新建、搜索、筛选、查看六阶段进度与红/黄/绿风险统计；项目投完归档后自动沉淀流入「历史投标书库」。
- 招标文件深度拆解（项目第 0 步起点）与补遗增量处理：上传招标文件后完成锚点解析与本机开源 OCR、多标包识别与选包（1 项目 = 1 标包）、星号条款与表格硬扫及分章脱敏抽取，结构化产出 6 张核心底表（含第六章官方规定格式范本库）；支持开标前导入《补遗 / 澄清答疑文件》做增量 Diff 并触发下游自动标黄待复核。
- 企业知识库（5 分类静态底座 Wiki + 轻量关系本体 + `pgvector`）：聚焦公司复用基础资料，分为企业信息与证照、资质与检测报告、业绩合同、供应商与产品参数、公共方案与模板 5 个分类；扫描件由阿里云本机开源 OCR（PaddleOCR/RapidOCR）识别，原图不出服务器、低置信度双栏人工复核；证书过期/临期预警与合同关键页缺页提醒。
- 历史投标书库（独立一级页面，双来源沉淀 + 防串标拆解）：专门管理已投过标的成品历史投标文件（区别于招标文件与编制中项目），承接本工作台 6 阶段定稿投完后的「系统归档」与冷启动人工上传的「历史上传」两个来源；支持投标结果标记（已中标 / 已投标 / 未中标）、按章自动拆解可复用「方案积木块」并清洗剥离旧甲方名称、旧项目编号、旧报价与旧日期后写入 `pgvector`，杜绝复用串标。
- 独立状态机驱动的六阶段人工门禁流水线：招标解读 → 材料匹配（确定性排雷 + CSV/Excel 报价参数导入 + 4 选 1 人工裁决）→ 大纲生成（锁定第六章法定一级目录 + 100% 评分项覆盖门禁）→ 内容填充（双区防覆写 + 黄色 `【待补充】` 定位 + 报价/偏离表代码确定性渲染与人民币大写单源联动 + 章节版本快照回滚）→ 整本拼装与格式排版（自动插入资质/合同原件扫描件附件页 + A4 实时预览 + 正文文本 0 字变更 Diff 守卫 + 草稿水印导出）→ 合规终审与导出（5 类终检含三大致命雷区扫描、一键回跳整改、红项阻断与 ≥8 字豁免永久留痕、导出 `.docx`/`.pdf` 及《未闭环风险自查提示页》）。
- 网页端 AI 助手与 7 个按阶段原子小 Skill：基于 DeepSeek Harness（MIT 开源）Web UI 插件化定制，按阶段按需加载 7 个原子小 Skill，配合单一常驻 DeepSeek 助手（`对话/任务`）与严格工具安全裁剪。
- 底部「系统设置」（4 个页签）：集成参数化校验规则配置与一键重算、AI 引擎与技能受控只读状态（含离线演示旁路开关，网页前端不展示不输入明文 API 密钥）、操作与外发记录（`audit_logs` / `llm_outbound_logs` 子切换）以及持久化后台任务（`async_jobs` 检查点与断点重试）。

**本期不做：**
- 桌面客户端与移动端原生 App（第一版仅做网页端，1440px 优先、兼顾 1280px）。
- 对接外部电子招投标平台的自动递交、`.ETND` 加密、CA 硬件签章或在线开标写入接口。
- 专员 A/B 互不可见的项目/历史标书硬隔离、负责人专属终审权限硬隔离与公开多租户注册（一期经项目负责人批准简化为 1–2 人登录共用，底层已预留 `org_id`/`owner_user_id`/`role` 字段供二期收紧 RLS 平滑启用；不修改 `intent/bid-workbench-v1.md` 原件）。
- 独立图数据库（如 Neo4j）部署与可视化动态本体图谱编辑器。
- 多角色自由辩论「专家团」（二期按需开启多角色协同能力）。
- AI 自动跳过人工确认、静默覆盖人工正文、手写报价数字表格或自动豁免废标项。
- 多人毫秒级 CRDT 实时协同编辑（一期采用章节级保存与版本快照）。

## 3. 用户与场景
一期面向 **1–2 名内部投标人员** 登录即共用同组织工作台（相对 `intent/bid-workbench-v1.md` 中的专员/负责人硬隔离，一期经项目负责人批准简化以加快首版落地，底层全表保留 `org_id` + RLS、`owner_user_id`、`role` 与操作人审计留痕，二期无需改表即可收紧 RLS 开启分层隔离）：

| 权限域 | 一期落地范围（1–2 名内部成员登录共用） | 二期演进预留 |
| --- | --- | --- |
| 登录与账号管理 | 除 `/login`、`/health` 外全站强制 Supabase Auth 登录；无公开注册，管理员通过后台或初始化脚本开户、停用与重置密码 | 扩展组织成员管理页 |
| 项目空间与历史投标书库 | 同组织（`org_id`）已登录内部成员共享新建、推进与归档编制中项目，以及查阅、上传、标记中标状态与复用历史投标书库中的成品标书与积木块 | 收紧 RLS 为专员仅看本人、负责人看全部 |
| 企业知识库（5 分类 Wiki） | 同组织全员可查看、上传、双栏复核 OCR、更新版本与删除静态企业资料（删除/覆盖须二次确认并记审计） | 按需增加资产密级 |
| 终审豁免与系统设置 | 同组织已登录成员可执行整改、填 ≥8 字豁免理由+二次确认放行、在底部「系统设置」调开放参数表、切换离线旁路并只读查阅 AI 受控状态、操作/外发记录与后台任务；每次操作永久记录 `actor_id` | 收紧为仅负责人可终审豁免与改规则 |

核心使用场景：
1. **企业静态建库与历史投标书冷启动入库**：在「企业知识库」（5 分类）上传公司资质、合同业绩与供应商参数（本机 OCR 识别并标红过期证书、标黄缺页合同），在「历史投标书库」上传本地已投旧标书并拆解为去旧甲方名的方案积木块入 `pgvector`。
2. **新建项目与招标文件拆解**：创建项目并上传招标文件，自动完成锚点解析、多标包选包与 6 张底表/官方格式范本拆解，开标前收到补遗通知可直接做增量 Diff。
3. **招标解读与材料排雷（阶段 1–2）**：逐条核对原文高亮确认废标条款；录入或导入 CSV/Excel 报价参数，由确定性引擎算出红/黄/绿风险与理由链，对缺口执行 4 选 1 人工裁决。
4. **大纲锁定与防幻觉起草（阶段 3–4）**：在第六章法定目录骨架上完成 100% 评分项覆盖门禁；文字章在独立草稿区起草并标注 `【待补充】`，报价与偏离表由代码确定性渲染并与人民币大写单源联动，支持章节版本回滚。
5. **整本拼装排版与终审导出（阶段 5–6）**：自动拼装封面目录、正文、确定性表格与原件扫描附件页，经 0 字变更 Diff 校验；阶段 6 跑完 5 类终检（含三大致命雷区），红项整改或填理由豁免留痕后导出 `.docx`/`.pdf` 去原电子招投标平台交标。
6. **离线验收与演示**：未配置 `DEEPSEEK_API_KEY` 时自动进入离线旁路，加载 `sample_data/` 脱敏样本跑通全流程并检出全部预设测试陷阱。

## 4. 功能需求与验收条件
| 编号 | 需求 | 验收条件（满足什么就算做对） |
| --- | --- | --- |
| F1 | 登录认证、账号初始化与组织级隔离（`security-compliance §2、§6`） | 1. 除 `/login`、`/health` 外未登录访问页面、插件路由或 API 一律返回 `401` 并跳登录页；无公开注册。<br>2. 管理员可通过 Supabase Auth 后台或受控脚本建号、停用与重置密码；一期同组织 1–2 名内部人员登录共用。<br>3. 全表强制带 `org_id` + Supabase RLS，双组织自动化测试验证跨组织访问返回 `403` 或空集；预留 `owner_user_id`、`role`。 |
| F2 | 项目空间与历史投标书库（独立沉淀 + 防串标拆解）（`ux-brand-standards §2、§4、§5`） | 1. **项目空间**聚焦编制中投标项目，支持新建、搜索、筛选（全部进行中 / 编制中 / 待终审）与归档；卡片展示 6 段进度条、当前阶段、红/黄/绿风险数（颜色+图标+文字）与开标倒计时；点击归档或在阶段 6 导出定稿后可沉淀流入「历史投标书库」（标记来源 `系统归档`）。<br>2. **历史投标书库**为独立一级页面，专门管理已投过标的成品历史投标文件（双来源：`系统归档` 与 `历史上传`），支持顶部统计卡、关键词搜索、投标结果筛选（`全部 / 已中标 / 已投标 / 未中标`）与来源筛选，详情区支持切换中标状态（写审计日志）、展开预览按章拆解的脱敏「方案积木块」、查看带水印归档原文与二次确认删除。<br>3. 点击「上传历史投标书」导入本地旧 Word/PDF 后，自动按章拆解为可复用方案积木块，清洗剥离旧甲方名称、旧项目编号、旧报价与旧日期为标准占位符，标记 `sanitized_legacy_entities = true` 并写入 `pgvector` 索引，杜绝复用串标。 |
| F3 | 招标文件深度拆解（第 0 步）与补遗增量 Diff（`security-compliance §3、§4`） | 1. 上传招标文件后经 `async_jobs` 异步执行：白名单与魔数头校验 → DOCX XML / PDF 页码坐标解析（纯图像页路由本机 OCR）→ 多标包识别与人工选包（1 项目 = 1 标包，过滤其他包段）→ 确定性切章与星号/表格硬扫 → 分章脱敏调用 `tender-clause-extract` 合并去重并回填原文锚点。<br>2. 结构化产出 **6 张核心底表**：① 项目元数据卡、② 废标红线清单、③ 评标细则与分值矩阵、④ 资格与证照业绩门槛表、⑤ 供货清单与技术参数规格表、⑥ **第六章官方规定格式范本库**（`tender_official_templates`，含投标函/授权书/开标一览表/偏离表/专项承诺书，阶段 4/5 直接套打严禁 AI 自造格式）。<br>3. 支持开标前导入《补遗 / 澄清答疑文件》（`doc_kind = 'addendum'`）仅做增量差异拆解，更新底表后由状态机自动将受影响下游阶段标为 `needs_review`。 |
| F4 | 企业知识库（5 分类静态底座 Wiki + 关系本体 + 本机开源 OCR）（`security-compliance §2、§3、§6`） | 1. 提供 **5 个清晰静态分类 Tab**（企业信息与证照、资质与检测报告、业绩合同、供应商与产品参数、公共方案与模板；历史投标文件独立归口至「历史投标书库」消除重复入口），支持上传 PDF/DOCX/PNG/JPG（文档 ≤ 50MB、图片 ≤ 20MB）。<br>2. 扫描件/图片由阿里云自有服务器本机开源 OCR（PaddleOCR/RapidOCR）识别，**原图不出服务器**；置信度 `< 85%` 字段标黄提供左右双栏人工复核弹窗。<br>3. 证书有效期确定性预警：已过期标红（`✕ 已过期`）、距到期 ≤ 预警阈值（默认 60 天）标黄（`! 即将到期`）、正常标绿（`✓ 有效`）；合同核查盖章页/签订日期页/供货范围页，缺页标黄提醒（样本 `PERF-006` 必须命中）。<br>4. 上传新版本、覆盖与删除均须二次确认并写审计日志，同步更新 `pgvector` 索引。 |
| F5 | 独立状态机门禁与跨阶段拦截（`security-compliance §4、§5`、`ux-brand-standards §3`） | 1. 六阶段受后端独立状态机管控，具备 5 种状态：`locked` / `not_started` / `in_progress` / `confirmed` / `needs_review`。<br>2. 前置阶段未 `confirmed` 时禁止经 UI、URL 或 AI 助手指令跳入后续阶段；上游实质变动自动将下游已完成阶段标黄 `needs_review`。<br>3. UI 操作与 AI 工具调用共用同一后端状态机校验器，任何“跳过确认/直接导出/篡改废标结论”指令一律被拦截并返回中文提示与审计记录。 |
| F6 | 阶段 1 · 招标解读与原文锚点溯源（`security-compliance §4、§5`、`ux-brand-standards §1、§2`） | 1. 消费 6 张拆解底表并按 12 板块导航展示，支持随时查看 6 张底表与导入补遗；每条条款标注 `[规则判断]`/`[AI 建议]`、置信度、三色风险与原文出处（章/条/页码）。<br>2. 支持「批量确认非关键高置信项（≥85%）」；**所有红色废标关键项与低置信度项（<85%）强制逐条人工核对确认**，批量操作自动跳过并提示原因。<br>3. 点击任意条款联动内置文档预览高亮对应原文并叠加当前登录账号水印；文档内嵌对抗提示词不改变规则结论、不触发非白名单工具。 |
| F7 | 阶段 2 · 材料匹配、确定性合规引擎与 4 选 1 裁决（`security-compliance §5`、`ux-brand-standards §1、§2、§3`） | 1. 按废标红线、资格与资质、评分项、技术参数、报价与零整比 5 类分组展示左右对照与确定性理由链；支持报价与技术参数网页编辑及 CSV/Excel 模板导入。<br>2. 严格按三层漏斗执行：确定性规则先算红/黄/绿 → `pgvector`+关键词召回候选 → **仅对红/黄缺口**调 AI 解释建议（绿项不消耗大模型 Token）。<br>3. 后端确定性规则引擎必须 100% 检出脱敏主样本 `tender_sample_02` + `bidder_profile_uav_grid_sample.json` 全部预设陷阱：`CERT-004` 过期（`2026-03-01 < 2026-05-06` 红）、`*1` 数据库未入目录缺截图（红）、`*3` 缺承诺书与兼容证明（红）、剔除 `PERF-004`（10kV）与 `PERF-005`（2022 年）并标黄 `PERF-006`（缺供货范围页）、有效业绩 `PERF-001/002/003` 不重复计分得 **`1.5` 分**（严禁错算为 `2.5` 分）、输入功率 `750W>700W` 与抗风 `11m/s<12m/s` 负偏离（黄）及外壳非铝合金扣 `2` 分、总报价 `462` 万 ≤ 限价 `488` 万（超限立即标红）、零整比 `52.44/46.0 = 1.14` 及假设基准价公式试算。<br>4. 缺失/存疑项打开 **4 选 1 人工裁决弹窗**：补素材 / 查历史 / **暂不响应**（强制校验 ≥8 字理由并自动流转至阶段 6 复核）/ 人工说明。 |
| F8 | 阶段 3 · 大纲生成与 100% 覆盖率门禁 | 1. 优先锁定拆解出的「第六章法定目录」为一级刚性骨架，调 `outline-planner` 将评分项与已确认素材绑定至二/三级节点，标注 `必答` / `评分` 徽章。<br>2. 支持增删（删章二次确认）、重命名、调序及评分项映射调整；须同时满足 **评分项覆盖率 100%、必答章节齐全、空标题 0 处** 方可解锁阶段 4。 |
| F9 | 阶段 4 · 内容填充、确定性渲染表格与版本回滚（`security-compliance §3`、`ux-brand-standards §1、§3`） | 1. 普通文字章节：逐章最小脱敏上下文调用 `section-draft-writer` 输出至独立「AI 建议草稿区」，与「人工正文区」物理隔离；逐段插入追加，整段覆盖人工内容须二次确认；缺数据处强制标出黄色 `【待补充：说明】` 并支持顶部清单点击定位快填，严禁编造数据。<br>2. **数字与结构化表格防幻觉铁律**：《开标一览表》《分项报价表》《商务偏离表》《技术偏离表》**一律由后端代码从阶段 2 数据确定性渲染**，并与总报价/人民币大写单源联动，严禁大模型手写数字表格。<br>3. 每次保存自动生成 `bid_section_versions` 快照，支持人工一键回滚历史版本（如 `v2 → v1`）；逐章确认后解锁阶段 5。 |
| F10 | 阶段 5 · 整本拼装、格式排版与 0 字变更 Diff 守卫（`ux-brand-standards §3、§5`） | 1. 按确定性顺序拼装整本 `.docx`：封面与签章框 → 自动 TOC → 法定套打表 → 阶段 4 正文与确定性偏离/报价表 → **按绑定关系自动在对应章节后插入资质证书/检测报告/合同业绩原件扫描图附件页** → 样式注入 → LibreOffice Headless 转 `.pdf`。<br>2. 提供 AI 样式建议卡、格式检查清单、页面/字体/行距/签章位实时参数，以及 A4 分区预览（封面与目录 / 正文与确定性偏离表 / 附件页原件扫描件）。<br>3. **代码级正文文本 0 字变更 Diff 守卫**：比对阶段 4 与阶段 5 规范化纯文本流与逐段 SHA-256，仅当变更字符数 = `0` 时显示绿色通过并允许确认阶段 5，点击可查看 Diff 证明；未终审导出草稿须二次确认并加「草稿-仅供内部核对」水印。 |
| F11 | 阶段 6 · 合规终审、三大致命雷区扫描、红项豁免与定稿导出（`security-compliance §5、§6`、`ux-brand-standards §2、§3`） | 1. 运行 **5 类确定性终检扫描器**：① 红色废标项闭环扫描；② 残余 `【待补充】` 全文正则扫描；③ **三大致命雷区扫描**（全篇金额含**人民币大写自动换算**/项目编号/招标人/工期/投标有效期单一数据源交叉一致校验；**旧甲方/旧项目名残留 0 处检测**防串标；**签章位与落款日期合法性核对**[落款日介于公告日与开标日之间]）；④ 阶段 2 暂不响应遗留汇入；⑤ 0 字 Diff 复验，并由 `supervisor-review-brief` 输出一页式简报。<br>2. 顶部展示待处理/高风险/已闭环/遗留问题 4 项动态统计卡，每条支持一键 **`打开位置 →`** 回跳对应阶段整改。<br>3. 导出定稿前存在未处理红项**强制弹窗阻断**；允许人工填写 **≥8 字豁免理由 + 二次确认** 放行，写入不可删除的 `review_decisions` 与 `audit_logs`，并在导出 `.docx`/`.pdf` 首页自动附带**《未闭环风险自查提示页》**，导出固化不可变快照。 |
| F12 | 7 个按阶段原子小 Skill、常驻 AI 助手与 DeepSeek Harness 受控裁剪（`security-compliance §1、§3、§4、§6`、`ux-brand-standards §1`） | 1. 拆为 7 个按阶段原子小 Skill（`bidding-skills/<name>/SKILL.md`，经 `skill-filesystem` 按需加载，按需搭配 `skill-office`）：`tender-clause-extract`、`gap-remediation-advisor`、`deviation-table-draft`、`outline-planner`、`section-draft-writer`、`consistency-and-placeholder-scan`、`supervisor-review-brief`。<br>2. 单一常驻 DeepSeek 助手（`对话/任务`）与当前阶段联动，回复标注「AI 建议，请以原文和规则校验为准」，禁用“AI 保证”“100% 准确”。<br>3. 前端隐藏终端（`ui-sidebar-terminal`）、插件市场（`ui-plugin-market`）与插件管理；`cordis.patch.yml` 禁用宿主机 shell/terminal、任意本地读写、`plugin_manager`、`computer-use`；通过 `ctx.tools.guard()`、`tools/post-execute`、`tools/result` 钩子强制白名单、跨阶段拦截、前置脱敏与外发记账。<br>4. 在底部「系统设置 → AI 引擎与技能」只读展示 DeepSeek API 受控连接状态、离线演示旁路开关、7 个原子小 Skill 清单与安全裁剪/守卫开启状态；**API 密钥仅存阿里云服务器环境变量，网页前端严禁输入或展示明文密钥**。 |
| F13 | 参数化校验规则配置（`security-compliance §5、§6`） | 1. 硬性废标算法代码固化，禁止前端编辑任意公式。<br>2. 在底部「系统设置 → 校验规则」开放参数化配置表（证书临期预警天数 1–730、星号识别符号集 `*`/`★`/`▲`、限价临近告警比例、合同必备关键页清单），修改写审计日志并支持「保存并对进行中项目一键重算」。 |
| F14 | 离线演示与测试模式（`security-compliance §2、§3`） | 未配置 `DEEPSEEK_API_KEY`（或在「系统设置 → AI 引擎与技能」开启离线演示旁路）时自动进入离线演示旁路，主区顶部温和展示离线提示条，零报错跑通 `sample_data/` 六阶段全流程并通过 F7 全部确定性陷阱校验。 |
| F15 | 系统设置中的后台任务、业务操作与外发台账（`security-compliance §2、§3、§6`） | 1. 在底部「系统设置 → 后台任务」展示 `async_jobs` 持久化任务队列（招标拆解、本机开源 OCR、补遗 Diff、逐章生成与导出进度、检查点状态），刷新页面自动续接，失败支持断点重试。<br>2. 在底部「系统设置 → 操作与外发记录」提供「业务操作记录（`audit_logs`）」与「AI 脱敏外发记录（`llm_outbound_logs`）」子切换，全部只追加不可删除；外发台账记录时间、组织、操作人、Skill、项目与段落定位，**零正文、零 PII**。 |

## 5. 页面与交互

### 5.1 全局导航框架与页面清单
全站采用 **统一可折叠左侧边栏（`240px` 展开 / `58px` 收起图标栏，`0.2s cubic-bezier(0.16, 1, 0.3, 1)` 过渡）+ 右侧主区 `48px` 极简上下文顶栏** 的整体布局，不设顶部横向大导航栏，项目内单栏合一承载全局导航、6 阶段推进与 7 组工作文件产物树（杜绝双左侧边栏嵌套），`1440px` 展开态下为中间工作区保留 `884px` 宽敞操作区，兼顾 `1280px` 流畅收起：
- **统一左侧边栏**：
  - 顶部品牌行（Logo + 智能标书工作台 + 折叠按钮）；
  - 上方主导航组（`工作台`）收敛为 **3 个纯业务入口**：`项目空间`（活跃项目数角标）、`企业知识库`（到期/缺页/OCR 预警角标）、`历史投标书库`（历史投标书份数角标）；
  - 中段动态滚动区（处于项目空间/知识库/历史投标书库时显示「最近项目」与快捷新建入口；进入项目工作区时切换为「当前项目切换器 + 6 阶段推进 + 7 组工作文件产物树」，收起 `58px` 时仍保留可点击图标与 1–6 阶段状态数字徽标）；
  - 底部固定区（`.sidebar-footer`）：三态主题切换（`系统 / 浅色 / 深色`，收起时图标循环切换）+ **`系统设置`** 按钮（齿轮图标）+ 登录账号状态条（绿点 + `内部成员1 · HTTPS 内部共用`）+ 「退出登录」入口。
- **右侧主区 `48px` 上下文顶栏**：左侧为当前页面标题或面包屑（含当前阶段徽章），右侧为四态演示切换器与项目内右侧 `DeepSeek 助手` 折叠/展开按钮。

| 页面 / 空间 | 路由 / 挂载位置 | 核心职责 | 唯一主按钮 |
| --- | --- | --- | --- |
| P0 登录页 | `/login` | Supabase Auth 内部账号登录（无公开注册），支持三态主题切换与中文出错态校验 | 登录工作台 |
| P1 项目空间 | `/projects` | 编制中投标项目总览、6 段进度、风险计数、新建项目（触发第 0 步拆解与选包）及归档沉淀至历史投标书库 | 新建投标项目 |
| P2 企业知识库 | `/kb` | 5 分类静态企业资产台账、Wiki 说明、证书到期/缺页预警与阿里云本机 OCR 左右双栏人工复核 | 上传资料 / 新版本 |
| P3 历史投标书库 | `/history-bids` | 独立管理已投完成品历史投标文件（系统归档 + 历史上传双来源）、中标状态标记、防串标清洗证明与可展开方案积木块预览 | 上传历史投标书 |
| P4 项目工作区（阶段 1–6） | `/projects/:id` | 统一左侧栏（6 阶段与 7 组产物树）+ 中间六阶段主工作台 + 右侧可折叠 DeepSeek 助手（`对话/任务`）及内置原文预览联动 | 确认当前阶段（阶段 6 为「终审通过并导出定稿」） |
| P5 系统设置 | 左侧栏底部「系统设置」入口 | 4 页签统一治理：校验规则（含一键重算）、AI 引擎与技能（DeepSeek Harness 只读受控状态与离线旁路，不展示明文密钥）、操作与外发记录（`audit_logs`/`llm_outbound_logs` 子切换）、后台任务（`async_jobs` 与断点重试）及退出登录 | 保存并对进行中项目一键重算 |

### 5.2 端到端主流程、状态机契约与 AI 能力边界
主流程：`登录 → 新建项目上传招标文件 → 第 0 步 AI 深度拆解（锚点/OCR、多标包选包、产出 6 张底表与第六章官方范本）→ 阶段 1 招标解读（支持 6 张底表查看与补遗增量 Diff）→ 阶段 2 材料匹配（确定性排雷 + 4 选 1 裁决）→ 阶段 3 大纲生成（100% 覆盖门禁）→ 阶段 4 内容填充（双区防覆写 + 确定性报价/偏离表 + 版本回滚）→ 阶段 5 整本拼装与排版（含原件附件页 + 0 字变更 Diff）→ 阶段 6 合规终审（5 类终检含三大致命雷区 + 红项阻断/豁免留痕）→ 导出定稿 .docx/.pdf 人工去原电子招投标平台交标`。

独立状态机契约（UI 点击与 AI 工具调用共用同一后端校验器）：
- 5 种阶段状态：`locked`（前置未确认锁定）、`not_started`（未开始）、`in_progress`（进行中）、`confirmed`（已确认）、`needs_review`（上游变更自动标黄待复核）；
- 任一已确认上游阶段发生变更（含导入补遗 Diff、撤销条款确认、更改裁决/报价、修改大纲或正文、章节回滚），后端状态机自动将所有下游阶段标为 `needs_review`；
- 跨阶段或越权工具调用进入 `ctx.tools.guard()` 时统一拦截并返回中文原因与审计留痕。

AI 能力边界矩阵：

| 阶段 | AI 可辅助事项（原子小 Skill） | 确定性代码硬执行事项 | 严禁 AI 参与 / 须人工拍板 |
| --- | --- | --- | --- |
| 第 0 步 & 阶段 1 | `tender-clause-extract` 分章提取条款与分类 | 锚点解析、本机 OCR、星号/表格硬扫、置信度分级、补遗 Diff 与状态机门禁 | 多标包选包、确认红项与低置信度条款 |
| 阶段 2 | `gap-remediation-advisor`、`deviation-table-draft`（仅红/黄缺口） | 证书过期、星号红线、业绩不重复计分、技术负偏离、限价/零整比/基准价公式 | 选用素材、4 选 1 裁决、填暂不响应理由、确认报价 |
| 阶段 3 | `outline-planner` 绑定评分项与素材至二/三级节点 | 锁定第六章法定一级骨架、100% 覆盖/必答/0 空标题门禁 | 增删调序并确认锁定大纲 |
| 阶段 4 | `section-draft-writer`、`consistency-and-placeholder-scan` 写独立草稿区 | 报价表/开标一览表/偏离表确定性渲染与人民币大写单源联动、双区物理防覆写、版本快照 | 采纳正文、补填 `【待补充】`、版本回滚与逐章确认 |
| 阶段 5 | 可选样式建议（不触碰正文） | 整本拼装（含原件扫描附件页）、`python-docx` 样式注入、正文 0 字变更 Diff 守卫、PDF 渲染 | 采纳版式参数、确认草稿水印导出 |
| 阶段 6 | `consistency-and-placeholder-scan`、`supervisor-review-brief` 一页式简报 | 5 类确定性终检（含三大致命雷区）、红项强阻断、不可删除审计、风险自查首页合成 | 逐条整改、填 ≥8 字豁免理由与二次确认导出 |

### 5.3 每页四态矩阵、视觉与文案规范及交互原型
每页四种状态设计（遵循 `ux-brand-standards §4、§6`，报错均采用“发生了什么 + 怎么办”，零英文错误码与代码栈）：

| 页面 | 空状态（告知第一步） | 加载中（显示进度） | 出错（发生了什么 + 怎么办） | 成功状态 |
| --- | --- | --- | --- | --- |
| P0 登录页 | “请使用管理员分配的内部账号登录智能标书工作台。” | 按钮置灰“正在验证登录信息…” | “登录失败，账号或密码不正确。请核对后重试，或联系管理员重置密码。” | 跳转项目空间并轻提示“欢迎回来”。 |
| P1 项目空间 | “还没有进行中的投标项目。点击「新建投标项目」上传招标文件开启第 0 步拆解。” | 卡片骨架屏 + “正在加载项目进度与风险概览…” | “项目列表暂时无法读取，网络连接可能中断。请点击「重新加载」。” | 展示编制中项目卡片、6 段进度与红/黄/绿计数。 |
| P2 企业知识库 | “当前分类下还没有企业资料。点击「上传资料」，支持 PDF、Word 与图片扫描件。” | 骨架屏 + 上传与本机 OCR 进度百分比 | “文件上传未成功，单文件须 ≤ 50MB 且仅支持 PDF/DOCX/图片。请调整后重试。” | 列表刷新并标出到期、缺页与本机 OCR 复核状态。 |
| P3 历史投标书库 | “还没有沉淀的历史投标书。点击「上传历史投标书」做冷启动防串标拆解，或在项目定稿后点击归档自动沉淀。” | 列表骨架屏 + “正在拆解历史标书方案积木块并清洗旧甲方信息…” | “历史投标书解析未完成，请核对文件格式（PDF/DOCX）且不超过 50MB 后重试。” | 展示双来源成品标书列表、中标状态、防串标证明与可展开方案积木块。 |
| P4 项目工作区 | 告知当前阶段第一步（如上传招标文件启动拆解或插入片段起草）。 | 显示 `async_jobs` 实时阶段进度条，支持取消与刷新续接。 | “解析或 AI 建议未完成，确定性规则校验与已编内容已安全保留。请点击重试或人工录入。” | 轻提示结果并更新左侧 6 阶段状态徽章。 |
| P5 系统设置 | “所选筛选条件下暂无操作或外发记录，请调整筛选范围。” | 表格骨架屏 + “正在加载规则参数、AI 受控状态与后台任务…” | “规则保存未生效，预警天数须在 1–730 天之间。请修改后重试。” | 提示“规则配置已保存并对进行中项目完成重算”，同步写审计日志。 |

视觉与文案标准（逐条落实 `ux-brand-standards §1–§6`）：
- **三态主题色值**（左侧栏底部支持跟随系统 / 浅色 / 深色即时切换）：浅色底 `#F6F6F7`、卡片 `#FFFFFF`、侧栏 `#FBFBFB`、主字 `#111113`、边框 `#E5E7EB`、红 `#B91C1C` / 黄 `#A16207` / 绿 `#15803D` / 蓝 `#1D4ED8`；深色底 `#0B0C0E`、卡片 `#121317`、侧栏 `#0F1014`、主字 `#F4F4F5`、边框 `rgba(255,255,255,0.09)`、红 `#F87171` / 黄 `#FBBF24` / 绿 `#34D399` / 蓝 `#60A5FA`。
- **字体与图标**：`-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif`，正文 `13px`，金额/编号/统计统一 `tabular-nums`，`1.5px` 线性 SVG 图标。
- **风险编码与术语**：仅用红（`✕ 废标风险`）、黄（`! 待人工确认`）、绿（`✓ 已满足`）且颜色+图标+文字三重编码；每条结论标注 `[规则判断]`/`[AI 建议]` 与原文出处；每页唯一主按钮；全站简体中文短句、先说结果再说原因，统一 8 项术语（招标文件、投标文件、废标项、星号条款、偏离表、资格条件、评分项、基准价）。
- **高保真可点击原型**：`specs/prototypes/bid-workbench-v1/index.html`（单文件纯静态 HTML/CSS/JS，零外部 CDN，浏览器双击即开，100% `sample_data/` 脱敏假数据，走通 P0 登录页与退出登录、左侧 3 主业务导航[项目空间 / 企业知识库 5 分类 / 历史投标书库独立页含筛选、中标标记、上传防串标拆解与可展开积木块]、底部系统设置 4 Tab[含 DeepSeek Harness 只读受控状态与离线旁路]、四态演示切换、知识库双栏 OCR 复核、第 0 步拆解与选包、6 张底表与补遗 Diff、六阶段全链路门禁与跨阶段 AI 拦截）。

## 6. 数据与集成

### 6.1 核心数据模型（Supabase PostgreSQL 轻量关系本体 + `pgvector` + 声明式 Schema）
在 `db/` 下维护声明式 SQL Schema，建模 6 类核心业务实体及异步任务与版本快照表：

| 类别 | 实体表（小写 `snake_case`） | 关键字段与类型 | 隔离与约束 |
| --- | --- | --- | --- |
| 租户与成员 | `organizations`、`user_profiles` | `organizations(id bigint identity pk, name text, created_at timestamptz)`；`user_profiles(id uuid pk references auth.users(id), org_id bigint fk, role text check (...), display_name_alias text)` | 租户根边界；预留 `role`（`specialist`/`supervisor`/`admin`） |
| 项目与任务 | `projects`、`project_stage_states`、`async_jobs` | `projects(id bigint identity pk, org_id bigint fk, owner_user_id uuid fk, title text, tender_code text, selected_package_name text, max_bid_limit_wan numeric(14,2), bid_deadline timestamptz, current_stage smallint, status text, is_historical_archive boolean)`；`project_stage_states(..., stage_no smallint, state text, confirmed_by uuid, confirmed_at timestamptz)`；`async_jobs(id bigint identity pk, org_id bigint, project_id bigint fk, job_type text, status text, progress_pct smallint, current_step text, checkpoint_json jsonb, error_message text, updated_at timestamptz)` | 全表 `org_id` + RLS；`async_jobs` 持久化长任务检查点支持刷新续接与断点重试 |
| 招标条款与范本 | `tender_documents`、`tender_clauses`、`tender_official_templates` | `tender_documents(..., doc_kind text check ('primary_tender'/'addendum'), storage_path text, file_hash text, page_count int, ocr_confidence numeric(5,4))`；`tender_clauses(..., section_group text, chapter text, clause_no text, page_no int, is_star_clause boolean, confidence numeric(5,2), requirement_text text, structured_constraint jsonb, source_type text, confirmed boolean)`；`tender_official_templates(..., template_code text, template_name text, storage_path text, field_schema jsonb)` | 区分主招标文件与补遗通知；原生留存第六章官方套打范本 |
| 企业资产与历史投标书 | `kb_nodes`、`kb_assets`、`history_bids`、`knowledge_embeddings` | `kb_nodes(..., parent_id bigint fk, category_tab text, title text, wiki_markdown text)`；`kb_assets(..., node_id bigint fk, asset_type text, title text, storage_path text, structured_meta jsonb, ocr_review_status text, version int)`；`history_bids(id bigint identity pk, org_id bigint fk, project_id bigint fk, source_kind text check ('system_archive'/'local_upload'), bid_outcome text check ('won'/'submitted'/'lost'), title text, bid_code text, submitted_at date, storage_path text, reusable_blocks jsonb, sanitized_legacy_entities boolean default false)`；`knowledge_embeddings(..., source_type text, source_id bigint, chunk_index int, content_excerpt text, embedding vector(1536))` | 企业静态知识库（5 分类）与成品「历史投标书库」（双来源+中标状态+防串标积木块）解耦存储并统一索引 `pgvector` |
| 匹配与报价 | `clause_matches`、`bid_pricing_items` | `clause_matches(..., clause_id bigint fk, matched_asset_ids bigint[], risk_level text, decision_source text, rule_code text, reasoning_chain jsonb, human_action text, human_reason text, confirmed_by uuid, confirmed_at timestamptz)`；`bid_pricing_items(..., item_name text, qty numeric(12,2), unit_price_wan numeric(14,4), subtotal_wan numeric(14,2), is_spare_part_group boolean)` | 金额/单价/零整比一律精确 `numeric`，禁用 `float` |
| 标书与排版 | `bid_sections`、`bid_section_versions`、`layout_configs` | `bid_sections(..., parent_id bigint fk, sort_order int, title text, is_mandatory boolean, render_mode text check ('narrative'/'deterministic_table'/'official_template'), mapped_scoring_ids bigint[], bound_asset_ids bigint[], human_content text, ai_draft_content text, placeholder_count int, content_sha256 text, confirmed boolean, version int)`；`bid_section_versions(id bigint identity pk, org_id bigint, section_id bigint fk, version int, human_content text, content_sha256 text, saved_by uuid, created_at timestamptz)`；`layout_configs(..., page_settings jsonb, last_diff_chars int, last_diff_verified_at timestamptz)` | 区分叙述章/确定性渲染表/官方套打表；版本快照支持一键回滚 |
| 治理与审计 | `review_decisions`、`rule_configs`、`audit_logs`、`llm_outbound_logs` | `review_decisions(..., reviewer_id uuid, decision text, waived_clause_ids bigint[], reason text check (char_length(reason) >= 8), snapshot_export_path text, created_at timestamptz)`；`rule_configs(...)`；`audit_logs(...)`；`llm_outbound_logs(..., actor_id uuid, project_id bigint, skill_name text, doc_id bigint, segment_ref text, redacted boolean, status text, latency_ms int, created_at timestamptz)` | 只追加禁止物理删除；外发台账零正文零 PII |

PostgreSQL 与 RLS 工程约束：业务表主键优先 `bigint generated always as identity`（对外暴露 ID 可选时间有序 UUIDv7，避免大表用随机 UUIDv4）；字符串用 `text` + `CHECK`、时间用 `timestamptz`、金额用 `numeric`；所有外键与 RLS 过滤列建 B-tree 索引，高频查询按等值列在前建复合索引（如 `(org_id, status, bid_deadline)`、`(org_id, project_id, risk_level)`、`(org_id, created_at desc)`），`structured_meta` 建 `GIN (jsonb_path_ops)`，`knowledge_embeddings.embedding` 建 HNSW 索引（`vector_cosine_ops`）；全表开启 RLS 并限定 `to authenticated`，策略统一用 `(select auth.uid())` 或 `private` schema 下 `security definer` 函数（`set search_path = ''` 并回收直接执行权）避免逐行重算。

### 6.2 外部服务集成与外发边界

| 服务 | 用途 | 外发数据范围 | 安全与降级约束 |
| --- | --- | --- | --- |
| Supabase（Auth / PostgreSQL + `pgvector` / Storage） | 登录认证、业务数据、向量索引、私有桶存储 | 元数据、切片、私有原件与定稿包（路径 `orgs/{org_id}/...`，短时 5 分钟签名链接） | 全表 RLS + 服务端双重 `org_id` 校验；服务密钥仅存服务端环境变量 |
| DeepSeek API | 7 个原子小 Skill 与常驻 AI 助手推理 | **仅发送当前任务所需最小文本片段或结构化字段**，发送前经脱敏钩子剥离人名、手机号、邮箱、身份证号与真实客户名 | 每次外发记 `llm_outbound_logs`（零正文零 PII）；文件内容与系统指令严格隔离；无 Key 自动进离线演示旁路 |
| 阿里云本机开源 OCR（PaddleOCR / RapidOCR） | 扫描件 PDF 与图片文字识别 | **仅在项目负责人已有阿里云服务器本机运行，原图不出自有服务器** | 异步限流队列执行；低置信度标黄双栏人工复核 |
| 外部电子招投标平台 | 不集成 | 无 | 导出 `.docx`/`.pdf` 后人工去原平台交标 |

## 7. 技术方案

### 7.1 核心技术选型（方案 A / B / C 对比）

1. **总体架构与网页端 Agent 底座**：
   - **方案 A（推荐，已由项目负责人决定）**：基于 `deepseek-ai/deepseek-harness`（MIT 开源，锁死基线版本）Web UI 插件化定制 + 后端独立 Python FastAPI（确定性合规引擎、文档锚点解析、本机 OCR、整本拼装与 0 字 Diff 导出）+ Supabase。
     - *利*：复用对话流、`skill-filesystem` 按需加载、`skill-office` 与 `ui-sidebar-documentpreview` 原文预览；经 `cordis.patch.yml` 与 `ctx.tools.guard()`/`tools/post-execute`/`tools/result` 钩子统一执行白名单、跨阶段拦截、前置脱敏与外发记账；确定性排雷与 OCR 留在 Python 后端 100% 可单测可复现。
     - *弊*：上游版本迭代较快需锁定基线并通过首步 PoC 验证 `./client` lazy-CJS 打包与阿里云单机内存峰值。
   - **方案 B（备选回退）**：完全自研 Next.js Web 前端 + Python FastAPI 受控 Runtime + Supabase。
     - *利*：前后端 100% 自主可控，无上游打包耦合，单机内存略低。
     - *弊*：对话流、Skill 调度与 Office/PDF 预览需从零开发，显著拉长一期工期。
   - **方案 C（不推荐）**：纯传统表单按钮式 Web 应用（无常驻对话助手与 Skill 编排）。
     - *利*：实现最简单、边界最窄。
     - *弊*：无法满足多阶段对话联动与后续平滑扩展需求。
   - *建议*：采用**方案 A**，并在阶段三 `plan` 首步安排 1–2 天 PoC 门禁验证；若触发阻断性打包或单机资源瓶颈，平滑回退至**方案 B**。

2. **数据存储与本体论建模**：
   - **方案 A（推荐，已由项目负责人决定）**：Supabase PostgreSQL 6 类核心业务实体轻量关系本体 + `pgvector` 混合检索 + 声明式 Schema。
     - *利*：单库满足事务一致性、RLS 隔离、确定性 SQL 校验与语义检索，零额外数据库运维。
     - *弊*：不适合超深度多跳图遍历（一期标书关系深度 ≤ 3 跳完全胜任）。
   - **方案 B**：Supabase + 独立图数据库（Neo4j）。*利*：原生多跳图谱遍历；*弊*：引入双写一致性与额外内存开销，拖慢一期。
   - **方案 C**：纯文档 JSON 存库。*利*：建表快；*弊*：跨项目资产复用与确定性校验难以维护。
   - *建议*：采用**方案 A**。

3. **扫描件与图片 OCR 识别**：
   - **方案 A（推荐，已由项目负责人决定）**：阿里云自有服务器本机部署开源 OCR（PaddleOCR / RapidOCR）+ 限流队列 + 低置信度标黄人工双栏复核。
     - *利*：原图 100% 不出自有服务器，彻底满足保密合规且无按页持续调用费用。
     - *弊*：占用本机 CPU/内存，需单机限流压测（纳入首步 PoC）。
   - **方案 B**：国内企业版云 OCR API + 外发台账。*利*：不占本机算力；*弊*：含公章与 PII 原图离开自有服务器，存在合规审批与按量计费负担。
   - **方案 C**：一期不做自动 OCR，纯人工录入。*利*：零开发成本；*弊*：无法检索扫描件正文。
   - *建议*：采用**方案 A**。

### 7.2 各阶段生成流水线与关键工程实现
1. **第 0 步双向拆解与长文档防爆上下文**：
   - 招标文件解析按 DOCX XML 节点树 / PDF `pymupdf`+`pdfplumber` 坐标（纯图像页转本机 OCR）切章，确定性预扫星号/否决词/金额日期后，按章最小脱敏片段调用 `tender-clause-extract` 合并去重产出 6 张底表与第六章官方套打范本；多标包经人工选包过滤非目标包段；开标前《补遗/澄清通知》仅做增量 Diff 并触发下游 `needs_review`。
   - 历史旧标书按章拆解为可复用方案积木块，正则+实体清洗剥离旧甲方名称、旧项目编号、旧报价与旧日期为占位符后写入 `pgvector`。
2. **阶段 2 三层匹配漏斗**：① 后端确定性规则引擎先按结构化字段硬算出红/黄/绿、业绩不重复计分、技术负偏离、限价/零整比/基准价；② `pgvector` + 关键词混合检索召回候选材料；③ **仅对红/黄缺口**调用 `gap-remediation-advisor` / `deviation-table-draft` 生成中文补救与偏离建议（绿色达标项不消耗大模型 Token）。
3. **阶段 3–4 骨架锁定、确定性表格与版本回滚**：
   - 阶段 3 锁定拆解出的第六章法定目录为一级刚性骨架，再由 `outline-planner` 挂评分项与素材至二/三级节点。
   - 阶段 4 普通文字章节按「本章条款 + 评分点 + 绑定素材 + 已去旧甲方名历史积木块 Top-3 + 官方范本」最小上下文调 `section-draft-writer` 流式输出至独立草稿区；《开标一览表》《分项报价表》《商务/技术偏离表》**由后端代码从阶段 2 数据直接确定性渲染并与总报价/人民币大写单源联动**，严禁大模型手写数字；每次保存落库 `bid_section_versions` 支持一键回滚。
4. **阶段 5 整本 `.docx` 拼装、0 字变更 Diff 与 PDF 渲染**：
   - `python-docx`/`docxtpl` 样式与正文分离拼装顺序：`封面与签章框 → 自动 TOC 目录 → 法定套打表 → 按阶段 3 顺序拼装阶段 4 正文与确定性偏离/报价表 → 按绑定关系自动在对应章节后插入资质证书/检测报告/合同业绩原件扫描图附件页 → 样式注入`。
   - 排版后重新提取纯文本流与阶段 4 基线做规范化字符级 Diff 与逐段 SHA-256 比对，断言 `added_chars == 0 && deleted_chars == 0` 方可通过阶段 5；经容器内 LibreOffice Headless（内置中文字体包）渲染 `.pdf`，草稿加水印、定稿有豁免前置生成《未闭环风险自查提示页》。
5. **阶段 6 五类确定性终检扫描器**：红项闭环扫描 + 残余 `【待补充】` 正则扫描 + **三大致命雷区扫描**（全篇金额含人民币大写/项目编号/招标人/工期/有效期单源一致校验、旧甲方/旧项目名残留 0 处检测、签章位与落款日期合法性核对）+ 阶段 2 暂不响应遗留汇入 + 0 字 Diff 复验 → 输出结构化终检 JSON 交 `supervisor-review-brief` 生成一页式简报。
6. **DSH 安全裁剪与 7 个原子小 Skill**：
   - 通过 `cordis.patch.yml` 隐藏 `ui-sidebar-terminal`、`ui-plugin-market` 与插件管理，禁用宿主机 shell/terminal、任意本地读写、`plugin_manager`、`computer-use`；通过 `ctx.tools.guard()`、`tools/post-execute`、`tools/result` 强制白名单、跨阶段状态机拦截、前置脱敏、写入 `llm_outbound_logs` 与离线旁路。
   - 7 个原子小 Skill 置于 `bidding-skills/<name>/SKILL.md`（`skill-filesystem` 按阶段按需加载，按需搭配 `skill-office`）：`tender-clause-extract`、`gap-remediation-advisor`、`deviation-table-draft`、`outline-planner`、`section-draft-writer`、`consistency-and-placeholder-scan`、`supervisor-review-brief`。

### 7.3 阶段三 `plan` 首步 PoC 门禁与部署路径
- **首步 PoC 门禁（1–2 天）**：全量编码前依次验证 ① 锁死版本 DSH `./client` lazy-CJS 自定义插件构建与 `ui-sidebar-documentpreview` 联动；② `cordis.patch.yml` 安全裁剪与工具钩子防提示词注入/脱敏/离线旁路；③ 阿里云目标规格单机运行 DSH + Python 确定性服务 + 本机开源 OCR + LibreOffice Headless 的峰值内存与 OCR 队列限流。
- **部署路径**：本地 Docker Compose 离线跑通全部测试与 `sample_data/` 演练 → 阿里云预发环境（HTTPS）验收 → 项目负责人授权后发布阿里云生产（Bot 不持有生产凭证）。

## 8. 非功能要求
逐条落实 `security-compliance §1–§7` 及性能与可靠性要求：
- **密钥与凭证（§1）**：所有密钥（Supabase、DeepSeek、签名密钥）仅存环境变量或服务器受保护文件，永不进 Git，仓库仅留 `.env.example`；Bot 不持有生产服务器与数据库凭证。
- **数据保密与隔离（§2）**：全表强制带 `org_id` + RLS，服务端查询显式带 `org_id`，双组织越权测试必过；授权用户可在原文预览核对本组织原件（叠加当前账号水印），日志、报错、大模型外发与代码仓库严禁出现文件正文、个人姓名、手机号、邮箱、身份证号；开发测试仅用 `sample_data/` 脱敏样本。
- **调用大模型与离线模式（§3）**：仅发当前原子 Skill 所需最小脱敏片段，发送前剥离 PII 与真实客户名，每次外发写入 `llm_outbound_logs`（零正文零 PII）；无 `DEEPSEEK_API_KEY` 时自动走离线演示旁路零报错运行。
- **防提示词注入（§4）**：文件内容按不可信数据与系统指令隔离，禁用宿主机高危工具与任意读写，确定性引擎独立运行，验收必含招标书注入对抗用例。
- **判断结论可追溯可确定（§5）**：废标项、资质过期、业绩不重复计分、负偏离、限价/零整比/基准价、三大致命雷区与正文 0 字变更 Diff 全部由确定性代码计算并绑定原文锚点。
- **访问控制、上传安全与审计（§6）**：除 `/login`、`/health` 全站强制登录；上传校验白名单扩展名、MIME、魔数头、大小上限（文档 ≤ 50MB、图片 ≤ 20MB）与随机对象键；全部写操作、阶段确认、豁免与导出记只追加不可删的 `audit_logs` 与 `review_decisions`。
- **部署安全（§7）**：阿里云服务器与域名全站 HTTPS（TLS 1.2+），Cookie 启用 `HttpOnly`/`Secure`/`SameSite=Lax`，严格执行本地 → 预发 → 负责人授权生产发布。
- **性能与可靠性**：常规交互 P95 ≤ 1.5s；144 页招标纯文本解析 ≤ 90s（10s 内回报进度）；确定性合规重算、三大雷区扫描与 0 字 Diff 校验 ≤ 2s；长耗时任务基于 `async_jobs` 持久化检查点支持页面刷新续接与断点重试；章节基于 `bid_section_versions` 支持一键回滚，定稿与豁免记录固化不可变快照并依托 Supabase 定时备份。

## 9. intent 未决问题的处理
| 未决问题 | 处理结果（已回答 / 转为关注点 / 推迟到下期） |
| --- | --- |
| 1. 倾向于用本体论组织业务数据，具体在第一版中怎么落地和做到什么粒度？ | 已回答（见第 10 节 #1，由项目负责人决定）——基于 Supabase PostgreSQL 建 6 类核心业务实体轻量关系本体 + `pgvector` 向量检索 + 声明式 Schema，一期不部署独立图数据库。 |
| 2. 希望部分校验规则能让业务人员自己配置，具体开放哪些规则及配置方式？ | 已回答（见第 10 节 #2，由项目负责人决定）——硬性废标逻辑代码固化，开放参数化配置表（证书临期预警天数、星号识别符号集、限价告警比例、合同关键页清单）并记审计日志。 |
| 3. 网页端的 Agent 辅助能力能否直接基于 DeepSeek Harness 开源项目实现？ | 已回答（见第 10 节 #3，由项目负责人决定）——采用锁死版本的 DeepSeek Harness（MIT 开源）Web UI 插件化定制 + 严格安全裁剪 + 7 个原子小 Skill，并在阶段三 `plan` 首步安排 1–2 天 PoC 门禁。 |
| 4. 扫描件和图片类文件的识别方式、外部服务调用合规边界及识别不准时的复核兜底？ | 已回答（见第 10 节 #4，由项目负责人决定）——在项目负责人已有阿里云服务器本机部署开源 OCR（PaddleOCR/RapidOCR），原图不出服务器，低置信度标黄人工双栏复核。 |
| 5. 一期是否需要多角色「专家团」入口，还是只保留「Skill」即可？ | 已回答（见第 10 节 #5，由项目负责人决定）——一期不做多角色「专家团」，专注 7 个按阶段原子小 Skill + 单一常驻 DeepSeek 助手，二期按需开启多角色协同。 |

## 10. 关注区域（需要拍板的冲突和风险）
| # | 关注点 | 涉及的规则 | 建议 | 需谁拍板 | 结论 |
| --- | --- | --- | --- | --- | --- |
| 1 | 本体论在第一版的落地粒度（Supabase 轻量关系本体 vs Neo4j vs 普通表） | `intent` 未决 #1 | 推荐方案 A：Supabase PostgreSQL 建 6 类核心实体 + `pgvector` + 声明式 Schema，一期不上 Neo4j | 项目负责人 | 已采纳方案 A + `pgvector`（由项目负责人决定）：基于 Supabase PostgreSQL 建模 6 类核心实体与关系并结合 `pgvector` 混合检索，遵循 PostgreSQL 与 RLS 最佳实践，一期不部署 Neo4j。 |
| 2 | 业务人员可配置校验规则的范围与方式 | `intent` 未决 #2、`security-compliance §5` | 推荐方案 A：硬性废标算法代码固化，仅开放参数化阈值配置表并记审计 | 项目负责人 | 已采纳方案 A（由项目负责人决定）：证书过期、星号废标、业绩不重复计分、超限价、零整比与基准价公式代码固化；开放临期预警天数、星号符号集、限价告警比例、合同关键页清单参数表并记审计日志。 |
| 3 | 网页端 Agent 底座选型与安全裁剪（DeepSeek Harness 插件化定制 vs 自研 Runtime vs 固定表单） | `intent` 未决 #3、`security-compliance §3、§4、§6` | 推荐方案 A：锁死版本 DSH 插件化定制 + 安全裁剪 + 7 原子 Skill，阶段三首步安排 1–2 天 PoC 门禁 | 项目负责人 | 已采纳方案 A（由项目负责人决定）：锁死 DSH 基线版本，隐藏终端与插件市场，禁用宿主机 shell、任意本地读写、`plugin_manager`、`computer-use`；经工具守卫钩子强制白名单、防注入、脱敏与记账；确定性排雷独立后端执行；阶段三 `plan` 首步安排 1–2 天 PoC 验证打包、安全裁剪与阿里云单机内存。 |
| 4 | 扫描件/图片 OCR 识别与敏感原图外发合规冲突 | `intent` 未决 #4、`security-compliance §2、§3`、`ux-brand-standards §1` | 推荐方案 A：阿里云本机部署开源 OCR（PaddleOCR/RapidOCR），原图不出服务器，低置信度标黄人工复核 | 项目负责人 | 已采纳方案 A（由项目负责人决定）：在已有阿里云服务器本机部署开源 OCR，原图不出自有服务器；提取文本脱敏后再按最小片段调 DeepSeek，低置信度标黄双栏人工复核。 |
| 5 | 第一期是否需要多角色「专家团」入口，还是只保留「Skill」 | `intent` 未决 #5、`ux-brand-standards §1、§5` | 推荐方案 A：一期只做 7 个阶段化原子小 Skill + 单一常驻助手 | 项目负责人 | 已采纳方案 A（由项目负责人决定）：一期不做「专家团」入口，专注 7 个按阶段原子小 Skill + 单一常驻 DeepSeek 助手，二期按需开启多角色协同。 |
| 6 | 原文高亮核对与敏感信息脱敏要求的规则冲突 | `ux-brand-standards §1` vs `security-compliance §2`、`intent` 约束 | 推荐方案 A：生产授权用户带账号水印查看本组织原件，日志/报错/外发/仓库/演示严格脱敏 | 项目负责人 | 已采纳方案 A（由项目负责人决定）：授权登录用户在原文预览中可核对本组织原件并叠加账号水印；系统日志、报错提示、大模型外发请求、代码仓库与测试演示严格零正文零 PII。 |
| 7 | 一期 1–2 人内部共用与 `intent` 专员/负责人隔离的阶段取舍 | `intent` 权限要求 vs `security-compliance §2` | 一期聚焦 1–2 人小团队快速落地，底层保留 `owner_user_id`/`role` 与审计留痕供二期平滑收紧 | 项目负责人 | 已拍板一期简化为 1–2 人登录共用（由项目负责人决定）：全站 HTTPS + Supabase Auth 登录墙，一期 1–2 名内部人员登录后共用项目、历史标书与知识库，暂不做专员间与负责人专属终审硬隔离；所有写操作与豁免记录 `actor_id` 到 `audit_logs`，底层预留字段供二期零迁移收紧（不修改 `intent/` 原件）。 |
| 8 | 红色废标项是否允许豁免放行导出定稿 | `ux-brand-standards §3`、`security-compliance §5、§6` | 推荐方案 A：红项强阻断，允许填 ≥8 字豁免理由 + 二次确认永久留痕放行并附风险自查首页 | 项目负责人 | 已采纳方案 A + 风险自查首页（由项目负责人决定）：导出定稿前有未处理红项强制弹窗阻断；允许人工填写 ≥8 字豁免理由并二次确认放行，不可删除留痕，导出首页自动附《未闭环风险自查提示页》。 |
| 9 | 历史旧标书冷启动防串标拆解与报价/参数表格导入 | `intent` 业务完整性 | 推荐方案 A：支持本地历史旧标书拆解为去旧甲方名方案积木块入库，以及 CSV/Excel 报价与参数导入 | 项目负责人 | 已采纳方案 A（由项目负责人决定）：一期支持本地历史旧标书按章拆解为方案积木块并清洗旧甲方/旧编号/旧报价写入 `pgvector`，以及分项报价与技术参数 CSV/Excel 模板导入和确定性校验。 |
| 10 | 跨组织隔离（`org_id`）一期是否按生产标准一步建齐 | `security-compliance §2` vs 一期团队规模 | 推荐方案 A：一期无公开多租户注册，但全表强制建 `org_id` + RLS 并过双组织越权测试 | 项目负责人 | 已采纳方案 A（由项目负责人决定）：一期无公开注册、默认单组织供 1–2 人共用，但全表强制建 `org_id` + Supabase RLS + 服务端强校验并通过双组织越权测试，守住安全基线并便于二期零迁移扩展。 |
