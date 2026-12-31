"""隔离的 M3 实栈验收编排。受控阈值、重启、真实本机解析与浏览器分开报告。
仅通过匿名管道交接本轮登录和上传材料，出现异常只返回预定义模块与行号。
"""

import json
import os
import select
import sys
from base64 import b64encode
from contextlib import redirect_stdout
from pathlib import Path
from typing import TextIO

from apps.api.clients.documents.split import LocalTenders
from apps.api.clients.offline import OfflineExtractor
from scripts.dev.local_stack import Stack, isolated
from tests.m2.live import _pipe
from tests.m2.service import Group
from tests.m3.controlled import Boundaries, calibration
from tests.m3.leases import long_tasks
from tests.m3.materials import addendum, packages
from tests.m3.observations import UPDATED, observe, reviews
from tests.m3.projects import empty_project, two_packages
from tests.m3.review import advance, ambiguous, audit, corrections, revise
from tests.m3.runtime import exercise, restart
from tests.m3.scope import Observe, cross_chapter
from tests.m3.sources import collision, docx_preview, original, parse_sources, repeated_nodes
from tests.test_tender_rls import run_tender_rls

UI_SECONDS = 600


def _browser(channel: TextIO, group: Group) -> None:
    frame = {
        "origin": group.origin,
        "account": group.account.account,
        "password": group.account.password,
        "primary": b64encode(packages().body).decode("ascii"),
        "delta": b64encode(addendum().body).decode("ascii"),
    }
    print(json.dumps(frame), file=channel, flush=True)
    if not select.select([sys.stdin], [], [], UI_SECONDS)[0]:
        raise RuntimeError("招标文件页面验收未按期结束")
    marker = sys.stdin.buffer.read(1)
    if not marker:
        return  # 页面失败时由浏览器断言报告原始失败位置。
    assert marker == b"1"
    with group.db.begin(group.account.uid) as unit:
        projects = unit.projects("本轮双标包巡检项目", "all")
        assert len(projects) == 1
    reviews(group, projects[0].id, 2)


def _tenders(group: Group, observer: Observe, channel: TextIO) -> None:
    single = empty_project(group)
    docx_preview(group, single)
    repeated_nodes(group)
    print("single", file=channel, flush=True)
    observer.calls.clear()
    ready = two_packages(group)
    observer.verify(group, ready)
    original(group, ready)
    print("tables", file=channel, flush=True)
    accepted = corrections(group, ready)
    observe(group, accepted, ("ready",))
    print("review", file=channel, flush=True)
    updated = revise(group.first, accepted)
    observe(group, updated, UPDATED)
    collision(group, updated)
    advance(group.first, updated)
    reviews(group, updated.id, 3)
    ambiguous(group.first, advance(group.first, single))
    print("delta", file=channel, flush=True)
    cross_chapter(group, observer)
    audit(group)
    print("conflicts", file=channel, flush=True)


def _run(stack: Stack, channel: TextIO) -> None:
    run_tender_rls(stack)
    print("isolation", file=channel, flush=True)
    restart(stack)
    print("restart", file=channel, flush=True)
    exercise(stack, Boundaries(), Boundaries(), calibration)
    print("limits", file=channel, flush=True)
    splitter, observer = LocalTenders(), Observe()
    parse_sources(splitter)
    print("sources", file=channel, flush=True)
    exercise(stack, splitter, observer, lambda group: _tenders(group, observer, channel))
    long_tasks(stack)
    print("leases", file=channel, flush=True)
    exercise(stack, splitter, OfflineExtractor(), lambda group: _browser(channel, group))


def _location(error: Exception) -> str:
    trace = error.__traceback__
    location = "live:0"
    caller = ""
    while trace is not None:
        source = Path(trace.tb_frame.f_code.co_filename)
        if source.parent == Path(__file__).parent or source.name in {
            "test_tender_rls.py",
            "local_stack.py",
            "init_account.py",
            "wire.py",
            "scenarios.py",
        }:
            if source.name == "wire.py" and not caller:
                caller = location + "/"
            location = f"{source.stem}:{trace.tb_lineno}"
        trace = trace.tb_next
    return caller + location


def main() -> int:
    """只接受 M3 显式入口。正常退出返回零，验收、超时或清理异常一律非零。"""
    if not (__debug__ and os.getenv("M3_LOCAL") == "1" and _pipe(sys.stdin) and _pipe(sys.stdout)):
        return 2
    channel = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                _run(stack, channel)
        except Exception as error:
            print(json.dumps({"failure": _location(error)}), file=channel, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
