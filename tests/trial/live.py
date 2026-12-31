"""本机试用验收总入口。空实例和临时栈完全分离，失败仅显示场景和代码位置。
不读取宿主凭据，不连接外部模型，不接受现有项目、数据目录或网址。
"""

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from time import monotonic

from scripts.dev.demo import SKILLS, verify_bundle
from scripts.dev.local_stack import Stack, isolated
from tests.deepseek_stub import Stub
from tests.m2.service import Group
from tests.m4.runtime import location
from tests.m7.runtime import exercise as offline_app
from tests.test_outbound_storage import run_outbound_storage
from tests.trial.artifacts import archive, publish
from tests.trial.controls import CUSTOM, accounting, configure, failures, questions, switch
from tests.trial.instance import Account
from tests.trial.journey import author, matching, scan, typeset
from tests.trial.ledger import inspect, paired
from tests.trial.persist import persistent
from tests.trial.runtime import exercise
from tests.trial.screens import browser, screens
from tests.trial.semantic import compare
from tests.trial.test_configuration import FLASH, PRO


def _interactive(stack: Stack, group: Group, stub: Stub, project: int) -> None:
    verify = stub.inspect
    assert verify
    start = stub.attempts

    def busy_once(raw: bytes) -> bool:
        assert verify(raw) and stub.calls[-1] == "assistant-message"
        stub.status = 429 if stub.attempts == start + 1 else 200
        stub.content = json.dumps({"text": CUSTOM})
        return True

    stub.inspect = busy_once
    try:
        owner = Account(group.account.account, group.account.password)
        browser("online", group.origin, owner, project)
    finally:
        stub.status, stub.content, stub.inspect = 200, None, verify
    assert stub.attempts == start + 2
    rows = paired(stack, group, stub)
    assert [r.status for r in rows[-4:]] == ["started", "failed", "started", "succeeded"]
    assert all(r.model == FLASH for r in rows[-4:])


def _online(stack: Stack, group: Group, stub: Stub) -> None:
    client = group.first
    stub.inspect = inspect(stack, group, stub)
    configure(group, stub)
    match = matching(client)
    text, key = author(client, match)
    assert "本章列明实施范围" in text.one(key).draft
    count = stub.attempts
    page = typeset(client, text)
    assert stub.attempts == count
    result = scan(client, page)
    assert "复查原文" in result.brief
    assert set(stub.calls) == set(SKILLS)
    rows = paired(stack, group, stub)
    assert all(r.model == PRO and r.status in {"started", "succeeded"} for r in rows)
    print("七项技能、原始授权与逐次实账", stub.attempts, flush=True)
    questions(group, stub, result)
    switch(stack, group, stub, result)
    failures(stack, group, stub, result)
    _interactive(stack, group, stub, result.id)
    count = stub.attempts
    accounting(stack, group, stub, result)
    final = publish(client, result)
    assert stub.attempts == count + 1
    archive(client, final)
    assert stub.attempts == count + 1
    print("两型号、在途切换、接账失败阻断、终审归档通过", flush=True)


def _check(phase: str, run: Callable[[], None]) -> bool:
    # 各场景用互相独立的新组织。保留每一项失败，在最终退出码中统一拒绝。
    started = monotonic()
    print("开始", phase, flush=True)
    try:
        run()
    except Exception as error:
        print(
            "试用验收失败",
            phase,
            type(error).__name__,
            location(error),
            file=sys.stderr,
            flush=True,
        )
        return False
    print("通过", phase, round(monotonic() - started, 1), "秒", flush=True)
    return True


def _temporary() -> None:
    with isolated() as stack:
        stack.migrate()
        checks = [
            _check("台账", lambda: run_outbound_storage(stack)),
            _check(
                "回环模型", lambda: exercise(stack, lambda group, stub: _online(stack, group, stub))
            ),
            _check(
                "成对语义",
                lambda: exercise(
                    stack, lambda group, stub: compare(stack, group, stub), semantic=True
                ),
            ),
            _check("实服页面", lambda: offline_app(stack, screens)),
        ]
    if not all(checks):
        raise AssertionError("至少一项临时栈验收失败")


def main() -> int:
    """无参本地执行，保留各阶段边界，未完成项和清理异常均非零退出。"""
    if not __debug__ or sys.argv[1:] or os.path.lexists(".env"):
        return 2
    if not Path("apps/web/dist/assets/client.js").is_file():
        return 2
    if not _check("归档", verify_bundle):
        return 1
    results = [_check("隔离栈", _temporary), _check("停启复读", persistent)]
    if not all(results):
        return 1
    print("试用版本机回环验收通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
