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

1. 对话草稿在标题下的元信息中写 `状态：草稿`。
2. 提交和开 PR 前，Bot 改为 `状态：待审批`，请项目负责人确认内容。
3. **项目负责人确认后**，Bot 在原分支将本次获批的制品改为 `状态：已批准`，提交并推送到同一个 PR。负责人核对状态、等待门禁通过后合并到 main，再进入下一阶段。

各阶段分支检查本次变更的 `intent/*.md`、`specs/*.spec.md`、`plans/*.plan.md` 和 `plans/*.architecture.md`，排除模板、README 和子目录。架构文档也要在头部单独写状态。在 `plan/<名称>` 分支交付配套架构时，与同名计划一起提交、一起更新状态。后续在 `feat/`、`fix/` 或 `gov/` 分支修改架构文档时同样检查其状态。

提交时检查暂存区，推送和 PR 检查相对 main 的差异。门禁只接受头部唯一的 `待审批` 或 `已批准`，无法代替负责人确认。合并后不会自动改写状态。
