"""以真实传输失败创建可重试任务，不向数据库预写失败状态。
使用临时组织和匿名管道，逐笔核实旧领取与新领取的独立终账。
"""

import json
import os
import subprocess
from pathlib import Path

from scripts.dev.local_stack import Stack
from tests.deepseek_batch_stub import BatchStub
from tests.m1.scenarios import JOBS
from tests.m2.service import Group
from tests.m2.wire import denied, request
from tests.m3.wire import tables
from tests.trial.batch_cases import NOTICE, chapters
from tests.trial.batch_variants import verify_rows
from tests.trial.guard_cases import submit, terminal
from tests.trial.ledger import paired

RETRY = ("normal", "normal", "failed", "normal", "normal", "rejected", "length")


def browser(
    group: Group, project: int, job: int = 0, revision: int = 0, *, mode: str = "retry"
) -> None:
    """仅向本轮浏览器进程传递回环登录资料和待核验场景。"""
    assert group.origin.startswith("http://127.0.0.1:")
    assert group.account.account.endswith("@example.com")
    data = dict(
        origin=group.origin,
        account=group.account.account,
        password=group.account.password,
        project=str(project),
        control=str(job),
        clean=str(revision),
    )
    env = {
        k: os.environ[k]
        for k in ("HOME", "PATH", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
        if k in os.environ
    }
    env.update(
        NODE_PATH=str(Path("apps/web/node_modules").resolve()), PLAYWRIGHT_NO_COPY_PROMPT="1"
    )
    subprocess.run(
        ["node", "-r", "tsx/cjs", "tests/e2e/batchRetry.ts", mode],
        env=env,
        input=json.dumps(data).encode(),
        check=True,
        timeout=360,
    )


def retry(stack: Stack, group: Group, stub: BatchStub) -> None:
    """第三章 503 时严格中止。同号手动重试的第三、四章响应异常，改为逐条待核。"""
    ticket = submit(group.first, chapters())
    prior = terminal(group.first, ticket)
    assert prior.status == "failed" and prior.progress == 10 and NOTICE not in prior.step
    first = paired(stack, group, stub)
    assert [r.status for r in first[1::2]] == ["succeeded", "succeeded", "failed"]
    assert not tables(group.first, ticket).rows
    endpoint = f"{JOBS}/{ticket.job}/retries"
    denied(group.other.post(endpoint, json=request(prior.revision)), 403, "FORBIDDEN")
    assert stub.attempts == 3
    browser(group, ticket.id, ticket.job, prior.revision)
    final = terminal(group.first, ticket)
    assert final.status == "succeeded" and final.progress == 100 and NOTICE in final.step
    assert final.revision > prior.revision
    current = tables(group.first, ticket)
    assert current.job == ticket.job and tables(group.peer, ticket) == current
    verify_rows(current, {3, 4})
    assert stub.sizes == [1, 1, 2, 1, 1, 2, 1]
    rows = paired(stack, group, stub)
    assert rows[: len(first)] == first
    new = rows[len(first) + 1 :: 2]
    assert [r.status for r in new] == ["succeeded", "succeeded", "rejected", "rejected"]
    assert all(f":j{ticket.job}:" in r.segment and r.document == first[0].document for r in rows)
    leases = [r.segment.split(":")[3] for r in rows[::2]]
    assert len(set(leases)) == 2 and leases == [leases[0]] * 3 + [leases[-1]] * 4
