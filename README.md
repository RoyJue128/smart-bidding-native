# smart-bidding-native · 智能标书工作台

按 Anthropic《AI 原生 SDLC 实战手册》搭建的项目：六个阶段各有一个专职 Bot，每个阶段向 Git 提交一份制品，下一阶段读它开工；项目负责人在关卡上审批。

```text
业务口述 → intent/（S1）→ specs/（S2）→ plans/（S3 只读规划）→ 源码（S3）
        → 独立验收 + evals/（S4）→ PR 评审 + 发布（S5）→ 监控 + lessons/（S6）→ 新的 intent/
```

- 给 Bot 和人看的项目说明：[AGENTS.md](AGENTS.md)
- 代码评审标准：[REVIEW.md](REVIEW.md)
- 首次克隆后执行 `make setup`，查看进度执行 `make next`
