"""本机阶段二验收。用真实临时栈检查材料、报价、裁决和规则重算。
命令行只输出固定检查点，不接收外部连接参数，浏览器另用独立临时身份。
"""

import os
import sys
from contextlib import redirect_stdout
from typing import TextIO

from apps.api.clients.embeddings import LocalEmbeddings
from scripts.dev.local_stack import Stack, isolated
from tests.m2.service import Group
from tests.m4.decisions import audit, decisions, delta, replace
from tests.m4.evidence import Advice, register, top_one, verify
from tests.m4.prices import boundaries
from tests.m4.publish import publishing, same_version
from tests.m4.recompute import recompute
from tests.m4.runtime import exercise, location
from tests.m4.sheets import spreadsheets
from tests.m4.wire import project
from tests.test_matching_rls import run_matching_rls


def _f7(group: Group, observer: Advice, out: TextIO) -> None:
    first = project(group.first, "本轮双包材料匹配")
    priced = boundaries(group, spreadsheets(group, first))
    print(
        "M4 已核验 XLS、XLSX、CSV、报价精度、限价与缺漏、预检绑定和假设试算", file=out, flush=True
    )
    proof = register(group)
    matched = verify(group, priced, proof, observer)
    same_version(group, matched)
    print("M4 已核验 F7 预标、锚点页与成员水印、真实本机建议调用范围", file=out, flush=True)
    confirmed, asset = decisions(group, matched)
    audit(group)
    print("M4 已核验 四种裁决、阶段二确认、组织隔离与离线审计", file=out, flush=True)
    replace(group, confirmed, asset)
    delta(group)
    print("M4 已核验 证据换版与限价补遗撤回旧判断", file=out, flush=True)


def _run(stack: Stack, out: TextIO) -> None:
    engine = LocalEmbeddings()
    observer = Advice()
    run_matching_rls(stack)
    publishing(stack)
    print("M4 已核验 实库迁移、匹配隔离、任务整单回滚和排队后归档", file=out, flush=True)
    exercise(stack, engine, lambda group: top_one(group, engine))
    print("M4 已核验 投标截止日筛选先于向量和混合检索截断", file=out, flush=True)
    exercise(stack, engine, lambda group: _f7(group, observer, out), observer)
    exercise(stack, engine, lambda group: recompute(stack, group))
    print("M4 已核验 F13 项目快照、适用集合与排除组", file=out, flush=True)


def main() -> int:
    """要求显式启用本地测试及断言，任一检查或回收失败均返回非零。"""
    if not __debug__ or os.getenv("M4_LOCAL") != "1":
        return 2
    channel = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                _run(stack, channel)
        except Exception as error:
            print("M4 未通过", location(error), file=channel, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
