"""本机 M6 必验入口。仅在独立临时栈执行正式确认、真实文档转换和越级拒绝。
实物不落入工作树。仅输出检查位置、样本计数和 PDF 字体自述名。
"""

import os
import sys
from contextlib import redirect_stdout
from typing import TextIO

from scripts.dev.local_stack import isolated
from tests.m2.service import Group
from tests.m4.evidence import Advice
from tests.m4.runtime import location
from tests.m5.observations import offline
from tests.m5.observer import Monitor
from tests.m5.prepare import prepare
from tests.m6.access import ALT, DEFAULT, advance, blocked, empty, obsolete, unavailable
from tests.m6.baseline import Baseline
from tests.m6.damage import drop_cell, drop_page, reorder, typo, wrong_image
from tests.m6.jobs import checkpoint, reclaim, stored
from tests.m6.prepare import chapters, confirmed, required
from tests.m6.probe import Observed
from tests.m6.results import damaged, export, missing, physical
from tests.m6.runtime import exercise
from tests.m6.upstream import late, restore
from tests.m6.wire import View, done, submit, view
from tests.test_layout_rls import run_layout_rls


def _sample(group: Group, probe: Observed, base: Baseline, out: TextIO) -> View:
    initial = empty(group, base.book)
    first = checkpoint(group, probe, initial, initial.config)
    initial_result = physical(group, probe, base, first)
    assert first.suggestion and first.suggestion.config == DEFAULT
    ticket = submit(group, first, first.suggestion.config, "suggestion")
    adopted = done(group, ticket)
    assert first.config != adopted.config == DEFAULT
    assert first.proof and adopted.proof and first.proof.proofId != adopted.proof.proofId
    assert first.proof.comparisons == adopted.proof.comparisons
    assert adopted.suggestion is None
    result = physical(group, probe, base, adopted)
    assert initial_result.font == result.font
    print(
        "M6 已核验 续做、采纳及重新渲染",
        len(base.segments),
        "个位置，零增删",
        result,
        file=out,
        flush=True,
    )
    obsolete(group, first, adopted)
    export(group, adopted)
    return advance(group, adopted)


def _leases(group: Group, probe: Observed, base: Baseline, prior: View, out: TextIO) -> View:
    updated = reclaim(group, probe, prior, ALT, "assemble")
    assert updated.states[4:] == ["in_progress", "needs_review"]
    serif = prior.font.actual
    seen = physical(group, probe, base, updated)
    assert serif != seen.font
    obsolete(group, prior, updated)
    print("M6 已核验 DOCX 旧领取迟到、确认后改参数和阶段六待核", seen, file=out, flush=True)
    config = DEFAULT.model_copy(update={"fontLabel": "仿宋"})
    current = reclaim(group, probe, updated, config, "inspect")
    seen = physical(group, probe, base, current)
    assert seen.font == serif and current.font.selected == "仿宋"
    print("M6 已核验 PDF 发布前重领、版本隔离和同版仅一次发布", seen, file=out, flush=True)
    return advance(group, current)


def _controls(group: Group, probe: Observed, base: Baseline, out: TextIO) -> None:
    initial = view(group.first, base.book)
    hard = done(group, submit(group, initial, DEFAULT), "blocked")
    actual = physical(group, probe, base, hard)
    blocked(group, hard)
    print("M6 已核验 硬性宋体未满足，零增删仍阻断", actual, file=out, flush=True)


def _negative(group: Group, probe: Observed, base: Baseline, prior: View, out: TextIO) -> View:
    current = missing(group, probe, prior, "config")
    current = missing(group, probe, current, "font")
    current = missing(group, probe, current, "watermark")
    current = missing(group, probe, current, "pagination")
    print(
        "M6 已核验 受控撤去版式参数或字体证据均拒绝，分页或水印缺证全页禁览", file=out, flush=True
    )
    for alter in (typo, reorder, drop_cell, drop_page, wrong_image):
        current = damaged(group, probe, base, current, alter)
        print("M6 已核验 实物差异定位和确认、下载阻断", alter.__name__, file=out, flush=True)
    return current


def _run(group: Group, monitor: Monitor, advisor: Advice, probe: Observed, out: TextIO) -> None:
    start = prepare(group)
    page, key, contract = chapters(group, monitor, start)
    unavailable(group, page)
    base = confirmed(group, page, key, contract)
    calls = list(advisor.calls)
    print("M6 已核验 双包、范本、四表、合同及证书授权页与阶段四确认", file=out, flush=True)
    prior = _sample(group, probe, base, out)
    current = _leases(group, probe, base, prior, out)
    stale = restore(group, base, current)
    late(group, probe, base, current, stale)
    assert calls == advisor.calls
    print("M6 已核验 成品后回退、重确后旧证明失效及迟到任务不覆盖改稿", file=out, flush=True)
    control = required(group, start)
    hard = confirmed(group, *chapters(group, monitor, control))
    ordinary = required(group, start, hard=False)
    optional = confirmed(group, *chapters(group, monitor, ordinary))
    calls = list(advisor.calls)
    _controls(group, probe, hard, out)
    approved = done(group, submit(group, view(group.peer, optional.book), DEFAULT))
    physical(group, probe, optional, approved)
    print("M6 已核验 建议、标题及其他包要求不误阻断", file=out, flush=True)
    last = _negative(group, probe, optional, approved, out)
    assert stored(group, last).status == "blocked"
    assert calls == advisor.calls
    offline(group)
    print("M6 已核验 业务审计、阶段五零偏离技能调用及离线零外发", file=out, flush=True)


def main() -> int:
    """缺真实依赖、业务断言或清理失败均返回非零，输出不得包含请求和文件。"""
    if not __debug__ or os.getenv("M6_LOCAL") != "1":
        return 2
    out = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                stack.migrate()
                run_layout_rls(stack)
                print("M6 已核验 重放迁移与排版隔离矩阵", file=out, flush=True)
                exercise(stack, lambda g, m, a, p: _run(g, m, a, p, out))
        except Exception as error:
            print("M6 未通过", location(error), file=out, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
