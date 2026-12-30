"""仅在匿名管道中供本机浏览器使用，独立读库验证关键用户操作后的项目状态。
通道只传本轮临时成员、项目号和固定验证结果，异常仅返回测试代码位置。
"""

import json
import os
import select
import sys
from contextlib import redirect_stdout
from pathlib import Path
from typing import TextIO
from uuid import uuid4

from apps.api.repositories.database import Unit
from scripts.dev.local_stack import isolated
from tests.m1.scenarios import _create
from tests.m2.live import _pipe
from tests.m2.service import Group
from tests.m2.wire import Change, denied
from tests.m3.projects import locked
from tests.m3.wire import route, tables
from tests.m4.runtime import location
from tests.m5.observations import offline
from tests.m5.prepare import prepare
from tests.m5.sections import change
from tests.m5.wire import book
from tests.m7.archives import copied, empty_project, inventory, status
from tests.m7.controls import complete, sparse
from tests.m7.decisions import report, scan, start
from tests.m7.prepare import SECONDARY, Case, case, project
from tests.m7.probe import Probe
from tests.m7.publish import physical
from tests.m7.runtime import exercise
from tests.m7.storage import journal
from tests.m7.wire import Archive, Page, view

TIMEOUT = 480


def _receive(value: bytes) -> None:
    if not select.select([sys.stdin], [], [], TIMEOUT)[0]:
        raise RuntimeError("页面核对超时")
    if os.read(sys.stdin.fileno(), 1) != value:
        raise RuntimeError("页面未按顺序完成操作")


def _send(group: Group, out: TextIO, project: int, control: int, clean: int = 0) -> None:
    member = group.account
    payload = {
        "origin": group.origin,
        "account": member.account,
        "password": member.password,
        "project": str(project),
        "control": str(control),
        "clean": str(clean),
    }
    print(json.dumps(payload), file=out, flush=True)


def _ready(group: Group, out: TextIO, sample: Case) -> Page:
    _receive(b"B")
    blocked = view(group.peer, sample.current)
    assert blocked.status == "ready" and not blocked.canExport and blocked.summary.red > 0
    assert not report(group, blocked).waivers
    print("blocked", file=out, flush=True)
    _receive(b"R")
    ready = view(group.peer, sample.current)
    assert ready.status == "ready" and ready.canExport and ready.summary.red == 0
    assert ready.brief == blocked.brief and ready.review == blocked.review
    decisions = report(group, ready).waivers
    assert decisions and all(w.reason == "已确认 接受 此风险" for w in decisions)
    assert all(row.waiver.reason == "已确认 接受 此风险" for row in ready.issues if row.waiver)
    print("ready", file=out, flush=True)
    return ready


def _downloads(group: Group, stage: Change, count: int) -> None:
    # 仅数浏览器操作者。实物比对由另一位授权成员执行，不能冲抵页面上的误下载。
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        result = tx.conn.execute(
            """select count(*),count(distinct request_id) from public.audit_logs
               where org_id=%s and actor_id=%s and target_type='项目' and target_id=%s
               and action='下载正式成品' and result='成功'""",
            (tx.actor.org, group.account.uid, str(stage.id)),
        ).fetchone()
        assert result == (count, count)


def _files(group: Group, out: TextIO, probe: Probe, ready: Page) -> Page:
    _receive(b"P")
    page = view(group.peer, Change(id=ready.id, revision=ready.revision + 1))
    assert page.status == "published" and page.formats == ["docx", "pdf"]
    assert len(probe.pairs) == len(probe.results) == 1
    stored = report(group, page)
    assert [entry.artifact.digest for entry in stored.files] == [f.digest for f in page.files]
    assert stored.snapshot == page.snapshot
    with group.db.begin(group.peer_uid) as tx:
        current = tx.project(page.id)
    assert current.status not in {"archived", "abandoned"}
    status(group, page, current.status)
    _downloads(group, page, 0)
    print(":".join(f.digest for f in page.files), file=out, flush=True)
    return page


def _receipt(probe: Probe, out: TextIO) -> Archive:
    _receive(b"T")
    reply = probe.archives.get(timeout=10)
    print(reply.model_dump_json(), file=out, flush=True)
    return reply


def _submitted(group: Group, page: Page, actual: Archive) -> None:
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        rows = tx.entries("history")
        [bid] = [r for r in rows if r.project == page.id and r.source == "system_archive"]
    receipt = Archive(
        id=page.id,
        revision=page.revision + 1,
        mode="submitted",
        snapshot=page.snapshot,
        history=bid.id,
        job=bid.job,
    )
    assert actual == receipt
    status(group, receipt, "archived")
    copied(group, receipt)


def _review(group: Group, probe: Probe, out: TextIO) -> None:
    inputs = prepare(group)
    sample = case(group, probe, inputs)
    control = empty_project(group)
    probe.browser = True
    _send(group, out, sample.current.id, control.id)
    ready = _ready(group, out, sample)
    page = _files(group, out, probe, ready)
    journal(group, page)
    physical(group, probe, sample, page)
    a, b, c = inventory(group)
    stop = _receipt(probe, out)
    assert stop.id == control.id and stop.revision == control.revision + 1
    _receive(b"A")
    _downloads(group, page, 2)
    status(group, Change(id=control.id, revision=control.revision + 1), "abandoned")
    assert inventory(group) == (a, b, c)
    print("abandoned", file=out, flush=True)
    submitted = _receipt(probe, out)
    _receive(b"S")
    _submitted(group, page, submitted)
    _downloads(group, page, 2)
    assert inventory(group) == (a + 1, b + 1, c + 1)
    print("submitted", file=out, flush=True)
    _receive(b"Z")
    _downloads(group, page, 3)
    assert probe.archives.empty()
    print("revisited", file=out, flush=True)


def _controls(group: Group, probe: Probe, out: TextIO) -> None:
    inputs = prepare(group)
    gaps = case(group, probe, project(group, inputs, SECONDARY, clean=True))
    initial = scan(group, start(group, gaps.current))
    sparse(gaps, initial)
    green = case(group, probe, complete(group, inputs, "联调独立齐备对照"))
    probe.browser = True
    _send(group, out, gaps.current.id, inputs.matched.id, green.current.id)
    _receive(b"C")
    check = view(group.peer, green.current)
    assert check.status == "ready" and check.summary.legacy == 0
    assert check.canExport and not any(row.waiver for row in check.issues)
    repeated = view(group.peer, gaps.current)
    assert repeated.review != initial.review and repeated.revision == initial.revision
    assert repeated.summary == initial.summary and repeated.issues == initial.issues
    sparse(gaps, repeated)
    print("controlled", file=out, flush=True)
    _receive(b"M")
    current = view(group.peer, gaps.current)
    assert current.review != repeated.review and current.revision == repeated.revision
    sparse(gaps, current)
    old = book(group.peer, current)
    revised = change(
        group, old, gaps.section, action="save", text="本轮正式修改，待重新核对。", confirmed=True
    )
    assert revised.states[3:] == ["in_progress", "needs_review", "needs_review"]
    state = tables(group.peer, revised)
    for stage in (5, 6):
        locked(group.peer, state, stage)
    blocked = group.peer.get(route(revised, "reviews"), params={"revision": revised.revision})
    denied(blocked, 409, "STAGE_CONFLICT")
    print("reopened", file=out, flush=True)


def _run(group: Group, probe: Probe, out: TextIO) -> None:
    scene = os.environ["M7_SCENE"]
    if scene in {"review", "controls"}:
        reply = group.first.get("/assets/client.js")
        assert reply.status_code == 200
        assert reply.content == Path("apps/web/dist/assets/client.js").read_bytes()
    if scene == "review":
        _review(group, probe, out)
    elif scene == "controls":
        _controls(group, probe, out)
    else:
        assert scene in {"offline", "visual"}
        control = empty_project(group)
        ticket = _create(group.first, uuid4(), "本地页面演练")
        _send(group, out, ticket["id"], control.id)
    _receive(b"X")
    offline(group)


def main() -> int:
    """仅执行临时栈，错误不含输入、身份或服务原文。"""
    if not (__debug__ and os.getenv("M7_LOCAL") == "1" and _pipe(sys.stdin) and _pipe(sys.stdout)):
        return 2
    out = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                exercise(stack, lambda g, p: _run(g, p, out))
        except Exception as error:
            print(json.dumps({"failure": location(error)}), file=out, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
