"""使用匿名管道交接本轮临时成员及项目，页面只调用真实同源 API。
两次回退之间经正式接口复核各章，阶段五已启动仅作为状态对照。
"""

import json
import os
import select
import sys
from contextlib import redirect_stdout
from time import monotonic
from typing import TextIO

from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.domain.workflow import Stage
from scripts.dev.local_stack import Stack, isolated
from tests.m2.live import _pipe
from tests.m2.service import Group
from tests.m2.wire import Change
from tests.m3.projects import locked
from tests.m3.wire import tables
from tests.m4.decisions import _advance
from tests.m4.prices import offer, save
from tests.m4.runtime import location
from tests.m4.wire import recalculate
from tests.m5.observations import history, offline, recorded
from tests.m5.observer import Monitor
from tests.m5.outline import TARGET, complete, planned
from tests.m5.prepare import Start, _project, prepare
from tests.m5.runtime import exercise
from tests.m5.sections import change, finalize
from tests.m5.upstream import expiry
from tests.m5.wire import Book, book, confirm, versions
from tests.test_sections_rls import start_stage_five

BROWSER_SECONDS = 480
TEXT = "本轮人工核实项目内容。"


def _received(group: Group, marker: bytes) -> bool:
    # 每次页面完成回退后只传一位次序和该次操作的标准 UUID。
    limit = 37
    end = monotonic() + BROWSER_SECONDS
    frame = b""
    while len(frame) < limit:
        left = end - monotonic()
        if left <= 0 or not select.select([sys.stdin], [], [], left)[0]:
            raise RuntimeError("章节页面超时")
        piece = os.read(sys.stdin.fileno(), limit - len(frame))
        if not piece:
            return False
        frame += piece
    assert frame[:1] == marker
    recorded(group, {"requestId": frame[1:].decode("ascii")})
    return True


def _current(group: Group, project: int) -> Book:
    with group.db.begin(group.peer_uid) as unit:
        state = unit.project(project)
    result = book(group.peer, Change(id=project, revision=state.revision))
    assert result.states == list(state.states)
    return result


def _control(stack: Stack, group: Group, page: Book, key: str, active: bool) -> Book:
    confirmed = finalize(group, page, key)
    assert confirmed.states[4:] == ["not_started", "locked"]
    if not active:
        return confirmed
    revision = start_stage_five(stack, group.account, page.id)
    with group.db.begin(group.peer_uid) as unit:
        current = unit.project(page.id)
        assert current.revision == revision and current.states[4] == Stage.ACTIVE
    state = _current(group, page.id)
    assert state.one(key).version == confirmed.one(key).version
    return state


def _rolled(group: Group, start: Book, key: str, saved: list[str]) -> Book:
    current = _current(group, start.id)
    assert current.revision == start.revision + 1 and not current.one(key).confirmed
    assert current.states[3:] == ["in_progress", "needs_review", "needs_review"]
    history(group, current, key, [*saved, TEXT])
    return current


def _second(group: Group, monitor: Monitor, start: Start) -> Book:
    # 未启动项目回退后已带待复核标志，另建项目可保留已启动对照的真实前态。
    match = save(group.first, _project(group, "已启动排版前态对照"), offer())
    ready = recalculate(group.first, match, materials=start.matched.materials, confirmed=True)
    current = _advance(group, ready)
    page = complete(group, planned(group, monitor, current))
    key = next(c.id for c in page.sections if c.title == TARGET)
    return change(group, page, key, action="save", text=TEXT)


def _reconfirm(group: Group, page: Book, key: str) -> Book:
    reviewed = change(group, page, key, "confirmations", confirmed=True)
    updated = confirm(group, reviewed, 4)
    locked(group.peer, tables(group.peer, updated), 6)
    return book(group.peer, updated)


def _browser(stack: Stack, group: Group, out: TextIO, monitor: Monitor) -> None:
    start = prepare(group)
    project = start.matched.id
    data = {
        "origin": group.origin,
        "account": group.account.account,
        "password": group.account.password,
        "project": str(project),
    }
    monitor.polling = True
    print(json.dumps(data), file=out, flush=True)
    if not _received(group, b"1"):
        return
    monitor.polling = False
    page = _current(group, project)
    [target] = [c for c in page.sections if c.title == TARGET]
    assert target.human == "保留的本地修改。" and target.version == 4 and target.confirmed
    edits = versions(group.peer, page, target.id)
    assert edits[1].text.startswith(TEXT + "\n") and edits[2].text == "另一页面保存的修改。"
    assert versions(group.peer, page, target.id)[0].text == TEXT
    for active in (False, True):
        if active:
            page = _second(group, monitor, start)
            [target] = [c for c in page.sections if c.title == TARGET]
        before = _control(stack, group, page, target.id, active)
        saved = [v.text for v in versions(group.peer, before, target.id)]
        print(("active" if active else "unstarted") + ":" + str(before.id), file=out, flush=True)
        if not _received(group, b"2" if not active else b"3"):
            return
        page = _rolled(group, before, target.id, saved)
        page = _reconfirm(group, page, target.id)
    expiry(group, page, target.id, start.report)
    offline(group)


def main() -> int:
    """拒绝非管道运行，缺少真实栈、验证失败或清理失败均返回非零。"""
    if not (__debug__ and os.getenv("M5_LOCAL") == "1" and _pipe(sys.stdin) and _pipe(sys.stdout)):
        return 2
    channel = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                monitor = Monitor()
                exercise(
                    stack,
                    LocalEmbeddings(),
                    lambda g: _browser(stack, g, channel, monitor),
                    monitor,
                )
                assert not monitor.invalid
        except Exception as error:
            print(json.dumps({"failure": location(error)}), file=channel, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
