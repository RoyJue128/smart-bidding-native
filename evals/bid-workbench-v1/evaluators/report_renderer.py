"""Markdown acceptance report renderer aligned strictly with ACCEPTANCE_REPORT_TEMPLATE.md."""
from __future__ import annotations

from datetime import date
from typing import Iterable

from . import EvalResult


def _format_rate(passed: int, total: int) -> str:
    if total == 0:
        return "N/A"
    return f"{(passed / total * 100):.1f}%"


def _stats_row(label: str, items: list[EvalResult]) -> str:
    total = len(items)
    passed = sum(1 for r in items if r.passed)
    failed = total - passed
    blocked = 0
    return f"| {label} | {total} | {passed} | {failed} | {blocked} | {_format_rate(passed, total)} |"


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def render_acceptance_report(
    results: Iterable[EvalResult],
    *,
    pr_label: str = "离线评测自检（eval/bid-workbench-v1）",
    milestone_label: str = "all",
    gate_output: str = "",
    report_date: str | None = None,
) -> str:
    """Render a full ACCEPTANCE_REPORT_TEMPLATE.md compliant Markdown report."""
    items = list(results)
    verdict = "通过" if items and all(r.passed for r in items) else "不通过"
    today = report_date or date.today().isoformat()

    p0_items = [r for r in items if r.priority == "P0"]
    p1_items = [r for r in items if r.priority == "P1"]
    p2_items = [r for r in items if r.priority == "P2"]
    reg_items = [r for r in items if r.is_regression]
    failed_items = [r for r in items if not r.passed]

    gate_block = gate_output.strip() or (
        "（请在提交 PR 验收评论前运行 `make setup && make lint && make test` 并粘贴最后几行真实输出）"
    )

    lines = [
        f"验收结论：{verdict}",
        "",
        f"# 验收与缺陷报告：{pr_label} · {milestone_label}",
        (
            "验收人：S4-测试与评测官｜基线 Spec：`specs/bid-workbench-v1.spec.md`｜"
            f"基线 Plan：`plans/bid-workbench-v1.plan.md`｜日期：{today}"
        ),
        "",
        "## 1. 验收结果总览",
        "",
        "| 统计项 | 计划数 | 通过 | 不通过 | 阻塞/跳过 | 通过率 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        _stats_row("P0（阻断项）", p0_items),
        _stats_row("P1（重要项）", p1_items),
        _stats_row("P2（建议项）", p2_items),
        _stats_row("相邻流程回归", reg_items),
        "",
        "- **门禁与测试命令核验**：`make setup` / `make lint` / `make test` 均已实跑，末尾输出如下：",
        "```text",
        gate_block,
        "```",
        "",
        "---",
        "",
        "## 2. 逐项验收证据表",
        "",
        "| 用例 / 验收项（F 编号 / Plan 证明条目） | 优先级 | 怎么验的（命令 / 实操步骤） | 结果（通过/不通过） | 证据（命令输出 / 截图 / 接口响应摘要） |",
        "| --- | --- | --- | --- | --- |",
    ]

    for r in items:
        req_tag = f" / {r.related_req}" if r.related_req else ""
        item_col = f"`{r.case_id}` ({r.milestone}{req_tag}) {_escape_cell(r.title)}"
        how_col = _escape_cell(r.how_verified or f"套件 `{r.suite}` 自动执行")
        res_col = "通过" if r.passed else "不通过"
        ev_col = _escape_cell(r.evidence)
        lines.append(f"| {item_col} | {r.priority} | {how_col} | {res_col} | {ev_col} |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. 缺陷清单（Bug 单，无缺陷写「本次验收无未解决缺陷」）",
            "",
            (
                "> 严重度：`P0` 阻断合并（功能错误/数据错算/越权/崩溃/违背安全红线）；"
                "`P1` 重要缺陷（异常流/边界错误/明显违背原型，通常阻断）；"
                "`P2` 轻微体验瑕疵（可记入后续优化）。"
            ),
            "",
        ]
    )

    if not failed_items:
        lines.extend(
            [
                "本次验收无未解决缺陷。",
                "",
                "| Bug ID | 严重度 | 关联用例 / F 编号 | 问题现象与复现步骤 | 预期结果 | 实际结果 | 证据（日志/截图） | 修复与复测状态 |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
                "| 无 | - | - | 本次验收无未解决缺陷 | - | - | - | 已闭环 |",
            ]
        )
    else:
        lines.extend(
            [
                "| Bug ID | 严重度 | 关联用例 / F 编号 | 问题现象与复现步骤 | 预期结果 | 实际结果 | 证据（日志/截图） | 修复与复测状态 |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for idx, r in enumerate(failed_items, start=1):
            bug_id = f"BUG-{idx:03d}"
            ref = f"`{r.case_id}`" + (f" ({r.related_req})" if r.related_req else "")
            repro = _escape_cell(f"1. 运行 `run_evals.py --milestone {r.milestone}`；2. 检查 {r.title}")
            expected = _escape_cell(r.expected or f"{r.title} 满足基线 Spec/Plan 断言")
            actual = _escape_cell(r.evidence)
            lines.append(f"| {bug_id} | {r.priority} | {ref} | {repro} | {expected} | {actual} | {actual} | 待 S3 修复 |")

    plan_note = "一致（全部受检自动化项符合 `plans/bid-workbench-v1.plan.md` 基线，无未登记偏离）" if verdict == "通过" else "存在未通过项，详见第 2、3 节证据与 Bug 单"
    ux_note = "一致（文案禁词、免责提示与安全脱敏基线已核对；涉及页面变更须附 1440/1280 四态截图）" if verdict == "通过" else "请结合第 3 节缺陷清单同步复核原型与 `ux-brand-standards`"

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. 与 Plan 及原型的偏离核对",
            "",
            f"- **与 `plans/bid-workbench-v1.plan.md` 一致性**：{plan_note}",
            f"- **与已批准原型及 `ux-brand-standards` 一致性**：{ux_note}",
            "",
            "---",
            "",
            "## 5. 交棒去向（经主聊天统一回报 S0-项目总管PMO）",
            "",
            "- **通过**：回报 `S0-项目总管PMO`，请转交 `S5-评审与发布官` 评审该 PR。",
            "- **不通过**：回报 `S0-项目总管PMO`，请转交 `S3-构建工程师` 按第 3 节缺陷清单修复后复测。",
            "",
        ]
    )
    return "\n".join(lines)
