# smart-bidding-native · 智能标书工作台

按 Anthropic《AI 原生 SDLC 实战手册》搭建的项目：六个阶段各有一个专职 Bot，每个阶段向 Git 提交一份制品，下一阶段读它开工；项目负责人在关卡上审批。

```text
业务口述 → intent/（S1）→ specs/（S2）→ plans/（S3 只读规划）→ 源码（S3）
        → 独立验收 + evals/（S4）→ PR 评审 + 发布（S5）→ 监控 + lessons/（S6）→ 新的 intent/
```

- 给 Bot 和人看的项目说明：[AGENTS.md](AGENTS.md)
- 代码评审标准：[REVIEW.md](REVIEW.md)
- 首次克隆后执行 `make setup`，查看进度执行 `make next`

## 制品审批状态

对话草稿用 `状态：草稿`。提交和开 PR 前，将标题下模板元信息里的状态改为 `待审批`。本地提交检查暂存区，推送和 PR 检查分支相对 main 的制品变更。检查范围为 `intent/*.md`、`specs/*.spec.md`、`plans/*.plan.md` 的直属文件，排除模板、README 和架构附件。请保留模板头部的行序和分隔符。

**原 PR 合入 main 即表示获批**，阶段接棒无需等待状态同步。合并后，[工作流](.github/workflows/approve-documents.yml)自动把本次变更中的 `草稿` 或 `待审批` 改为 `已批准`，提交到 `gov/approve-pr-<原 PR 号>`。项目负责人在 Actions → 合并后更新阶段制品状态 → 对应运行摘要点击「查看差异并开 PR」，确认只有状态变化，添加 `governance-approved` 标签，待门禁通过后合并。此时 main 才显示新状态。

GitHub [默认限制公开仓库的 `pull_request_target` 事件](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target)。工作流监听 main 的 `push`，先用 `pull-requests: read` 确认新提交恰好对应本仓库一个合入 main 的 PR。确认后第二个作业才申请 `contents: write`，只运行更新前 main 的脚本。无需额外密钥、开启自动建 PR 或放宽保护。若关联暂未建立，核对合并记录后重跑该次 push 工作流。

删除的文件、符号链接和合并后又发生变化的版本会跳过，重命名只看新路径。无变化不提交，重跑复用相同补丁。若 main 已前进，按必需检查提示更新分支并复核差异。同名分支内容不符或 PR 文件清单不完整时任务会失败，负责人需核对分支或经治理 PR 补录。
