"""只在显式 M5 入口运行实库回环验收，浏览器由原测试入口串行启动。
使用独立组织区分规则和证据失效，不把临时状态对照当作排版实测。
"""

import os
import sys
from contextlib import redirect_stdout
from typing import TextIO

from apps.api.clients.embeddings import LocalEmbeddings
from scripts.dev.local_stack import Stack, isolated
from tests.m2.service import Group
from tests.m4.runtime import location
from tests.m5.amendments import amendments
from tests.m5.early import early
from tests.m5.late import late, lose
from tests.m5.observations import offline
from tests.m5.observer import Monitor
from tests.m5.outline import complete, planned
from tests.m5.prepare import prepare
from tests.m5.runtime import exercise
from tests.m5.sections import edit, finalize, rollback
from tests.m5.upstream import pricing, rendered, rules, withdraw
from tests.test_sections_rls import run_sections_rls


def _scenarios(group: Group, monitor: Monitor, out: TextIO) -> None:
    start = prepare(group)
    print("M5 已核验 双包实件、范本水印、材料复核和阶段二确认", file=out, flush=True)
    mapped = planned(group, monitor, start.matched)
    page = complete(group, mapped)
    rendered(group, page)
    print("M5 已核验 刚性目录、覆盖门禁、同版发布和确定性四表", file=out, flush=True)
    edited, key = edit(group, monitor, page, start)
    retry = lose(group, monitor, edited, key)
    revised = late(group, monitor, retry, key, restore=False)
    recovered = late(group, monitor, revised, key, restore=True)
    assert monitor.drafts >= 6 and not monitor.invalid
    print("M5 已核验 草稿隔离、并发保存、失租重试和迟到任务", file=out, flush=True)
    final = finalize(group, recovered, key)
    restored = rollback(group, final, key)
    print("M5 已核验 逐章确认、历史追加、阶段五六待复核和越级拒绝", file=out, flush=True)
    updated = pricing(group, monitor, restored, key)
    amendments(group, monitor, start)
    print("M5 已核验 已确认大纲和正文分别修改、全下游待复核与三入口拦截", file=out, flush=True)
    fresh = withdraw(group, monitor, updated, key, start.history)
    rules(group, fresh, key)
    early(group, start)
    print("M5 已核验 补遗生效、原值提交、等价重算与改价后的权限", file=out, flush=True)
    assert monitor.plans >= 2 and not monitor.invalid
    offline(group)
    print(
        "M5 已核验 变价重建、人工内容保留、历史撤回、规则失效、业务审计和零外发",
        file=out,
        flush=True,
    )


def _run(stack: Stack, out: TextIO) -> None:
    run_sections_rls(stack)
    print("M5 已核验 临时库组织隔离与章节版本矩阵", file=out, flush=True)
    monitor = Monitor()
    exercise(stack, LocalEmbeddings(), lambda group: _scenarios(group, monitor, out), monitor)


def main() -> int:
    """只允许在本机入口启用断言运行。初始化、业务或清理失败均返回非零。"""
    if not __debug__ or os.getenv("M5_LOCAL") != "1":
        return 2
    out = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                _run(stack, out)
        except Exception as error:
            print("M5 未通过", location(error), file=out, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
