#!/usr/bin/env python3
"""制品驱动的环：判断"刚发生的事"之后该谁接棒。确定性脚本，不调用任何大模型。

两种用法：
  python3 scripts/loop/route.py --branch spec/bid-risk-scan --event merged   # 某个 PR 合并/打开后，下一棒是谁
  python3 scripts/loop/route.py --status                                     # 看所有需求各走到哪一步（make next）

Orca 里各 Bot 的自动化被 GitHub 事件唤醒后，第一步就跑它：结果里的 next_bot 不是自己就安静结束。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gates"))
from rules import split_branch  # noqa: E402

S1, S2, S3, S4, S5, S6 = (
    "S1-需求头脑风暴",
    "S2-产品与设计",
    "S3-构建工程师",
    "S4-测试与评测官",
    "S5-评审与发布官",
    "S6-监控与收环官",
)

ROUTES = {
    ("intent", "merged"): (
        S2,
        "spec",
        "intent/{slug}.md 已获批合入 main。先读 .agents/skills/security-compliance 和 ux-brand-standards，"
        "按 specs/TEMPLATE.md 写 specs/{slug}.spec.md，在 spec/{slug} 分支提交并开 PR；"
        "把关注区域列在 PR 描述里，然后向项目负责人汇报等待审批。",
    ),
    ("spec", "merged"): (
        S3,
        "plan",
        "specs/{slug}.spec.md 已获批合入 main。进入只读规划：不改任何代码，读 intent 和 spec，"
        "按 plans/TEMPLATE.md 写 plans/{slug}.plan.md，在 plan/{slug} 分支开 PR，等待项目负责人盘问和批准。",
    ),
    ("plan", "merged"): (
        S3,
        "build",
        "plans/{slug}.plan.md 已获批合入 main。在 feat/{slug} 分支按计划实现；偏离计划时在同一个提交里更新 plan；"
        "完成前跑 make lint 和 make test 并原样贴出输出；开 PR。",
    ),
    ("feat", "opened"): (
        S4,
        "verify",
        "feat/{slug} 的 PR 已打开。以全新视角按 .agents/verifier/VERIFIER.md 验证，只报告不改代码，"
        "结论写在 PR 评论里；通过则通知 S5 评审，不通过则通知 S3 修复。",
    ),
    ("fix", "opened"): (
        S4,
        "verify",
        "fix/{slug} 的 PR 已打开。先确认第一个提交是一个会失败的复现测试，再按 .agents/verifier/VERIFIER.md 验证，"
        "只报告不改代码；通过则通知 S5，不通过则通知 S3。",
    ),
    ("feat", "merged"): (
        S5,
        "deploy",
        "feat/{slug} 已合入 main。部署到预发环境并验证；准备生产发布后停下，等待项目负责人授权，不得自行发布生产。",
    ),
    ("fix", "merged"): (
        S5,
        "deploy",
        "fix/{slug} 已合入 main。部署到预发环境并验证；准备生产发布后停下，等待项目负责人授权；"
        "并通知 S4 把这个问题补成一条永久回归评测。",
    ),
}


def route(branch: str, event: str) -> dict:
    prefix, slug = split_branch(branch)
    hit = ROUTES.get((prefix, event))
    if not hit:
        return {"branch": branch, "event": event, "slug": slug, "next_bot": None, "action": None,
                "instruction": "这个事件不需要自动接棒。"}
    bot, action, text = hit
    return {"branch": branch, "event": event, "slug": slug, "next_bot": bot, "action": action,
            "instruction": text.format(slug=slug)}


def status(root: str = ".") -> list[dict]:
    """按 slug 汇总各需求当前阶段。"""
    def slugs(pattern: str, suffix: str) -> set[str]:
        out = set()
        for path in glob.glob(os.path.join(root, pattern)):
            name = os.path.basename(path)
            if name in ("TEMPLATE.md", "README.md"):
                continue
            out.add(name[: -len(suffix)] if name.endswith(suffix) else name)
        return out

    intents = slugs("intent/*.md", ".md")
    specs = slugs("specs/*.spec.md", ".spec.md")
    plans = slugs("plans/*.plan.md", ".plan.md")
    rows = []
    for slug in sorted(intents | specs | plans):
        if slug in plans:
            stage, nxt = "plan 已批准", f"{S3} 在 feat/{slug} 实现（或已完成，见 PR 记录）"
        elif slug in specs:
            stage, nxt = "spec 已批准", f"{S3} 只读规划，写 plans/{slug}.plan.md"
        else:
            stage, nxt = "intent 已批准", f"{S2} 写 specs/{slug}.spec.md"
        rows.append({"slug": slug, "stage": stage, "next": nxt})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--branch")
    ap.add_argument("--event", choices=("merged", "opened"))
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()

    if args.status:
        rows = status()
        if not rows:
            print(f"main 上还没有已批准的 intent。下一步：项目负责人找 {S1} 聊需求。")
        for r in rows:
            print(f"- {r['slug']}：{r['stage']} → 下一步：{r['next']}")
        return 0
    if not (args.branch and args.event):
        ap.error("需要 --branch 和 --event，或者 --status")
    print(json.dumps(route(args.branch, args.event), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
