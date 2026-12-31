"""以匿名管道为本轮浏览器提供一份临时身份和可匹配项目。
材料经正式接口上传和复核，报价与裁决留给页面操作。
"""

import json
import os
import select
import sys
from base64 import b64encode
from contextlib import redirect_stdout
from typing import TextIO

from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.domain.matches import Matches
from scripts.dev.local_stack import isolated
from tests.m2.live import _pipe
from tests.m2.service import Group
from tests.m2.wire import Change
from tests.m4.evidence import register
from tests.m4.materials import quote_rows
from tests.m4.prices import sheet, verify_totals
from tests.m4.runtime import exercise, location
from tests.m4.wire import fetch, project

WAIT_SECONDS = 480


def _browser(group: Group, out: TextIO) -> None:
    active = project(group.first, "本机阶段二核验")
    report = register(group).expired
    data = {
        "origin": group.origin,
        "account": group.account.account,
        "password": group.account.password,
        "project": str(active.id),
        "report": str(report.id),
        "version": str(report.revision),
        "prices": b64encode(sheet(*quote_rows()).body).decode("ascii"),
    }
    print(json.dumps(data), file=out, flush=True)
    if not select.select([sys.stdin], [], [], WAIT_SECONDS)[0]:
        raise RuntimeError("阶段二页面超时")
    marker = sys.stdin.buffer.read(1)
    if not marker:
        return
    assert marker == b"1"
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Matches)
        state = unit.matching(active.id)
        assert state and state.revision > active.revision and state.rule_version == 1
        assert state.project == active.id and state.package == "1"
    verify_totals(fetch(group.peer, Change(id=active.id, revision=state.revision)))


def main() -> int:
    """拒绝终端输入输出。私有管道和隔离栈完整结束时返回零。"""
    if not (__debug__ and os.getenv("M4_LOCAL") == "1" and _pipe(sys.stdin) and _pipe(sys.stdout)):
        return 2
    channel = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                exercise(stack, LocalEmbeddings(), lambda group: _browser(group, channel))
        except Exception as error:
            print(json.dumps({"failure": location(error)}), file=channel, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
