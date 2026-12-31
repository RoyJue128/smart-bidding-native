"""集中执行新增的回环场景。每组另建临时组织，不接触已有实例。
逐条对照当前成果与原始账目，不能以任务成功代替确认，也不能以历史任务推测结果。
"""

import os
import sys

from scripts.dev.demo import SKILLS
from scripts.dev.local_stack import Stack, isolated
from tests.deepseek_stub import Stub
from tests.m1.scenarios import JOB, JOBS
from tests.m2.service import Group
from tests.m4.wire import Match, fetch
from tests.m5.wire import Book, book, outline
from tests.m7.wire import Page, view
from tests.trial import batch_sources as sources
from tests.trial import batch_variants as batches
from tests.trial.batch_blocks import barriers, lost_lease, revoked_actor, stale_rules
from tests.trial.batch_cases import NOTICE, SKILL
from tests.trial.batch_retry import RETRY, browser, retry
from tests.trial.controls import configure, failures, questions, switch
from tests.trial.journey import (
    BODY,
    _confirm,
    _decide,
    _mapped,
    _queued,
    _save,
    matching,
    scan,
    typeset,
)
from tests.trial.ledger import inspect, paired
from tests.trial.live import _check
from tests.trial.runtime import exercise
from tests.trial.test_configuration import PRO

_GOOD = ("gzip", "fenced", "mixed", "metadata")
_BAD = ("length", "rate_limit", "timeout", "truncated", "rejected", "rejected")


def _author(group: Group, match: Match) -> Book:
    client = group.first
    before, key = _mapped(client, _decide(client, match))
    tree = outline(group.peer, before)
    assert tree.fallback and tree.status == "confirmed" and tree.coverage.ready
    assert not any(NOTICE in node.title for node in tree.nodes)
    browser(group, before.id, mode="3")
    original = before.one(key)
    assert not original.fallback
    ticket = _queued(
        client, before, f"sections/{key}/drafts", "chapter_draft", version=original.version
    )
    item = book(client, ticket)
    assert book(group.peer, ticket) == item
    draft = item.one(key)
    assert draft.fallback and not draft.confirmed and draft.human == original.human
    assert draft.version == original.version and draft.draft.startswith("技术方案从使用场景出发")
    assert NOTICE not in draft.draft and "本章列明实施范围" not in draft.draft
    assert not any(part.fallback for part in item.sections if part.id != key)
    browser(group, item.id, mode="4")
    for part in item.sections:
        if not part.confirmed:
            if part.mode == "text" and not part.human:
                item = _save(client, item, part.id)
            item = _save(client, item, part.id, confirm=True)
    assert item.one(key).human == BODY and all(p.confirmed for p in item.sections)
    return book(client, _confirm(client, item, 4))


def _jobs(stack: Stack, group: Group, stub: Stub, result: Page) -> None:
    rows = paired(stack, group, stub)
    assert set(stub.calls) == set(SKILLS)
    failed: set[int] = set()
    for row in rows[1::2]:
        assert row.model == PRO and row.project == result.id
        assert row.status == ("succeeded" if row.skill == SKILL else "rejected")
        if row.status == "rejected":
            failed.add(int(row.segment.split(":")[2][1:]))
    kinds = set()
    for identifier in failed:
        job = JOB.validate_json(group.first.get(f"{JOBS}/{identifier}").content)
        assert job.id == identifier and job.project == result.id
        assert job.status == "succeeded" and job.progress == 100 and job.step.endswith(" " + NOTICE)
        assert job.step.count(NOTICE) == 1
        kinds.add(job.kind)
    assert kinds == {"match_recalculate", "outline_plan", "chapter_draft", "review_scan"}
    print("七技能账目", len(rows), "拒收后本机完成任务", len(failed), flush=True)


def skills(stack: Stack, group: Group, stub: Stub) -> None:
    """抽取正常，其他六种技能均拒收。随后正常重扫，问答错误仍须原样返回。"""
    configure(group, stub)
    client = group.first
    verify = inspect(stack, group, stub)

    def reject(raw: bytes) -> bool:
        assert verify(raw)
        stub.body = None if stub.calls[-1] == SKILL else b"{}"
        return True

    stub.inspect = reject
    match = matching(client)
    assert fetch(group.peer, match) == match
    for row in match.findings:
        assert row.fallback is (row.risk != "green")
        if row.fallback:
            assert row.advice.startswith("【本机") and "待核" in row.advice
            assert NOTICE not in row.advice
    browser(group, match.id, mode="2")
    written = _author(group, match)
    before = stub.attempts
    page = typeset(client, written)
    assert stub.attempts == before
    result = scan(client, page)
    assert result.fallback and view(group.peer, result) == result
    assert result.brief.startswith("终审简报（本机规则 · 扫描快照）") and NOTICE not in result.brief
    _jobs(stack, group, stub, result)
    browser(group, result.id, mode="6")
    stub.body, stub.inspect = None, verify
    start = stub.attempts
    current = scan(client, result)
    assert not current.fallback and current.review != result.review
    assert current.summary == result.summary and current.proofId == result.proofId
    assert "复查原文" in current.brief and view(group.peer, current) == current
    after = paired(stack, group, stub)[2 * start + 1 :: 2]
    assert after and all(r.status == "succeeded" for r in after)
    browser(group, current.id, mode="clear")
    questions(group, stub, current)
    switch(stack, group, stub, current)
    failures(stack, group, stub, current)


def main() -> int:
    """单一无参数入口。缺少执行条件、任一场景失败或回收失败均非零退出。"""
    if not __debug__ or sys.argv[1:] or os.path.lexists(".env"):
        return 2
    with isolated() as stack:
        checks = [
            _check("直接与协议来源", sources.adapter),
            _check("实库来源", lambda: batches.exercise(stack, (), sources.service)),
            _check("逐项剔除与空候选", lambda: batches.exercise(stack, _GOOD, batches.variants)),
            _check("全批回退与补遗", lambda: batches.exercise(stack, _BAD, batches.manual)),
            _check("原任务重试", lambda: batches.exercise(stack, RETRY, retry)),
            _check("终账后停用", lambda: exercise(stack, lambda g, s: revoked_actor(stack, g, s))),
            _check("规则过期", lambda: exercise(stack, lambda g, s: stale_rules(stack, g, s))),
            _check("实库失租", lambda: exercise(stack, lambda g, s: lost_lease(stack, g, s))),
            _check("拒绝降级", lambda: exercise(stack, lambda g, s: barriers(stack, g, s))),
            _check("六技能和问答", lambda: exercise(stack, lambda g, s: skills(stack, g, s))),
        ]
    print("批次联调通过组数", sum(checks), "/", len(checks), flush=True)
    return int(not all(checks))


if __name__ == "__main__":
    sys.exit(main())
