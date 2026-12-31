"""在受限管道内为真实浏览器提供本机双项目，两个项目均走正式阶段四确认。
仅通过管道传递合成身份和定位代号，测试结束清理临时服务与文档。
"""

import json
import os
import select
import sys
from contextlib import redirect_stdout
from typing import TextIO

from scripts.dev.local_stack import isolated
from tests.m2.live import _pipe
from tests.m2.service import Group
from tests.m2.wire import Change
from tests.m4.evidence import Advice
from tests.m4.runtime import location
from tests.m5.browser import _received
from tests.m5.observations import offline
from tests.m5.observer import Monitor
from tests.m5.prepare import prepare
from tests.m6.access import blocked
from tests.m6.baseline import Baseline
from tests.m6.damage import drop_page, typo, wrong_image
from tests.m6.jobs import stored
from tests.m6.prepare import chapters, confirmed, required
from tests.m6.probe import Observed
from tests.m6.results import damaged, physical
from tests.m6.runtime import exercise
from tests.m6.wire import View, view


def _current(group: Group, base: Baseline) -> View:
    project = base.book.id
    with group.db.begin(group.peer_uid) as tx:
        latest = tx.project(project)
    return view(group.peer, Change(id=project, revision=latest.revision))


def _receipt(group: Group, probe: Observed, base: Baseline, out: TextIO) -> None:
    actual = _current(group, base)
    assert actual.status == "confirmed" and actual.states[4] == "confirmed"
    assert len(probe.results) == len(probe.sources) == 2
    physical(group, probe, base, actual)
    docx = stored(group, actual).docx
    assert docx
    probe.polling = False
    damaged(group, probe, base, actual, drop_page)
    ref = base.originals[0].ref
    print(
        f"{docx.digest}:{ref.section}:{ref.asset}:{ref.revision}:{ref.page}", file=out, flush=True
    )


def _browser(group: Group, monitor: Monitor, advisor: Advice, probe: Observed, out: TextIO) -> None:
    start = prepare(group)
    main = confirmed(group, *chapters(group, monitor, start))
    hard = confirmed(group, *chapters(group, monitor, required(group, start)))
    calls = list(advisor.calls)
    probe.polling = True
    data = {
        "origin": group.origin,
        "account": group.account.account,
        "password": group.account.password,
        "project": str(main.book.id),
        "hard": str(hard.book.id),
    }
    print(json.dumps(data), file=out, flush=True)
    if not _received(group, b"1"):
        return
    _receipt(group, probe, main, out)
    if not select.select([sys.stdin], [], [], 480)[0]:
        raise RuntimeError("排版页面验收超时")
    if not os.read(sys.stdin.fileno(), 1) == b"2":
        return
    damaged(group, probe, main, _current(group, main), wrong_image)
    print("changed", file=out, flush=True)
    if not select.select([sys.stdin], [], [], 480)[0]:
        raise RuntimeError("差异页面验收超时")
    if os.read(sys.stdin.fileno(), 1) != b"4":
        return
    damaged(group, probe, main, _current(group, main), typo)
    probe.polling = True
    print(main.key, file=out, flush=True)
    if not select.select([sys.stdin], [], [], 480)[0]:
        raise RuntimeError("字体页面验收超时")
    if os.read(sys.stdin.fileno(), 1) != b"3":
        return
    current = _current(group, hard)
    physical(group, probe, hard, current)
    blocked(group, current)
    assert calls == advisor.calls
    offline(group)


def main() -> int:
    """强制匿名管道。错误仅通过文件名和行号定位，保留真实退出状态。"""
    if not (__debug__ and os.getenv("M6_LOCAL") == "1" and _pipe(sys.stdin) and _pipe(sys.stdout)):
        return 2
    channel = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                exercise(stack, lambda g, m, a, p: _browser(g, m, a, p, channel))
        except Exception as error:
            print(json.dumps({"failure": location(error)}), file=channel, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
