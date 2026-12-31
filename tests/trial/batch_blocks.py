"""通过正式选包接口核验回退边界。仅在临时实例注入记账故障和授权复核错误。
组织换模走真实设置请求，未结账场景始终最后执行，不改库绕过熔断。
"""

from threading import Event
from unittest.mock import patch
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import Outcome
from apps.api.domain.records import Database, Transaction
from apps.api.domain.workflow import Actor
from apps.api.repositories.outbound import OutboundStore
from apps.api.services import tender_tasks
from apps.api.services.outbound import Ledger, Scope
from apps.api.services.tender_state import Inputs
from scripts.dev.init_account import create_account, disable_account
from scripts.dev.local_stack import Stack, isolated
from tests.deepseek_stub import Stub
from tests.m1.scenarios import revoked, signed_in
from tests.m2.leases import _state
from tests.m2.rules import _form, _rules, _save
from tests.m2.service import Group, _member
from tests.m3.leases import _expire, _stale
from tests.m3.wire import tables
from tests.trial.batch_cases import NOTICE, chapters
from tests.trial.controls import MODEL, configure, setting
from tests.trial.guard_cases import submit, terminal
from tests.trial.ledger import entries, inspect, paired
from tests.trial.live import _check
from tests.trial.runtime import exercise
from tests.trial.test_configuration import FLASH, PRO


def _blocked(group: Group) -> None:
    ticket = submit(group.first, chapters())
    job = terminal(group.first, ticket)
    assert (job.status, job.progress) == ("failed", 10) and NOTICE not in job.step
    state = tables(group.first, ticket)
    assert state.job == job.id and not state.rows and state.status == "decomposing"


def _recheck(stack: Stack, group: Group, stub: Stub, fault: Code) -> None:
    # 仅替换本地复核结果。必须走完原检查，并且拒绝的状态已在独立连接可见。
    original = Scope.check
    count = stub.attempts
    rejected = False

    def check(scope: Scope, tx: Transaction, skill: str) -> None:
        nonlocal rejected
        original(scope, tx, skill)
        if stub.attempts > count:
            assert entries(stack, group)[-1].status == "rejected"
            rejected = True
            raise BusinessError(fault)

    with patch.object(Scope, "check", check):
        _blocked(group)
    assert rejected and stub.attempts == count + 1
    assert paired(stack, group, stub)[-1].status == "rejected"


def _switch(stack: Stack, group: Group, stub: Stub) -> None:
    observe = inspect(stack, group, stub)
    count = stub.attempts

    def switch(raw: bytes) -> bool:
        assert observe(raw)
        setting(group.peer, MODEL, model=FLASH)
        return True

    stub.inspect = switch
    try:
        _blocked(group)
        assert group.first.get(MODEL).json()["model"] == FLASH
        assert stub.attempts == count + 1
        finish = paired(stack, group, stub)[-1]
        assert finish.status == "rejected" and finish.model == PRO
    finally:
        stub.inspect = observe


def lost_lease(stack: Stack, group: Group, stub: Stub) -> None:
    """用真实任务时钟收紧当前领取期限。待后台完全退出后再查终账与成果。"""
    configure(group, stub)
    verify = inspect(stack, group, stub)
    execute = tender_tasks._execute
    closed = Event()
    expired: list[int] = []

    def receive(raw: bytes) -> bool:
        assert verify(raw)
        row = entries(stack, group)[-1]
        job = _expire(group, int(row.segment.split(":")[2][1:]))
        assert job.project == row.project and job.kind == "tender_package"
        expired.append(job.id)
        return True

    def track(db: Database, actor: Actor, inputs: Inputs, identifier: int) -> None:
        try:
            execute(db, actor, inputs, identifier)
        finally:
            if identifier in expired:
                closed.set()

    stub.inspect = receive
    stub.body = b"{}"
    with patch.object(tender_tasks, "_execute", track):
        ticket = submit(group.first, chapters())
        assert closed.wait(120)
    assert expired == [ticket.job] and stub.attempts == 1
    job = _state(group, ticket.job)[0]
    assert job.expired and job.status == "running" and NOTICE not in job.step
    _stale(group, job)
    assert paired(stack, group, stub)[-1].status == "rejected"
    current = tables(group.peer, ticket)
    assert current.status == "decomposing" and not current.rows


def revoked_actor(stack: Stack, group: Group, stub: Stub) -> None:
    """隔离栈新增一名发起人。真实终账后停用，再等待本次后台执行完全退出。"""
    configure(group, stub)
    member = create_account(stack, administrator=group.account)
    stub.inspect = inspect(stack, group, stub)
    stub.body = b"{}"
    closed = Event()
    execute = tender_tasks._execute
    finish = Ledger.finish
    disabled: list[int] = []

    def end(ledger: Ledger, request: UUID, status: Outcome) -> None:
        finish(ledger, request, status)
        last = entries(stack, group)[-1]
        assert last.request == request and last.status == status == "rejected"
        disable_account(stack, group.account, member)
        disabled.append(int(last.segment.split(":")[2][1:]))

    def track(db: Database, actor: Actor, inputs: Inputs, identifier: int) -> None:
        try:
            execute(db, actor, inputs, identifier)
        finally:
            if identifier in disabled:
                closed.set()

    with (
        signed_in(group.origin, _member(member, "投标专员")) as client,
        patch.object(Ledger, "finish", end),
        patch.object(tender_tasks, "_execute", track),
    ):
        ticket = submit(client, chapters())
        assert closed.wait(120) and disabled == [ticket.job]
        revoked(client)
    assert stub.attempts == 1 and paired(stack, group, stub)[-1].status == "rejected"
    job = _state(group, ticket.job)[0]
    assert job.status != "succeeded" and NOTICE not in job.step
    current = tables(group.first, ticket)
    assert current.status == "decomposing" and not current.rows


def stale_rules(stack: Stack, group: Group, stub: Stub) -> None:
    """在原件已筛查、第一批尚未返回时经正式设置接口改变星号规则。"""
    configure(group, stub)
    rules = _rules(group.first)
    assert set(rules.starSymbols) == {"*", "★", "▲"}
    form = _form(rules, rules.certWarnDays, rules.limitWarnPct)
    form["starSymbols"] = ["★"]
    verify = inspect(stack, group, stub)

    def change(raw: bytes) -> bool:
        assert verify(raw)
        _save(group.first, form, rules.revision + 1)
        return True

    stub.inspect = change
    stub.body = b"{}"
    _blocked(group)
    assert _rules(group.first).starSymbols == ["★"]
    assert stub.attempts == 1 and paired(stack, group, stub)[-1].status == "rejected"


def _unfinished(stack: Stack, group: Group, stub: Stub) -> None:
    record = OutboundStore.outbound

    def reject(
        store: OutboundStore,
        request: UUID,
        project: int,
        skill: str,
        segment: str,
        status: str,
        model: str | None,
    ) -> None:
        if status != "started":
            raise BusinessError(Code.OFFLINE)
        record(store, request, project, skill, segment, status, model)

    before = paired(stack, group, stub)
    count = stub.attempts
    with patch.object(OutboundStore, "outbound", reject):
        _blocked(group)
    pending = entries(stack, group)
    assert pending[:-1] == before and pending[-1].status == "started"
    _blocked(group)
    assert entries(stack, group) == pending and stub.attempts == count + 1


def barriers(stack: Stack, group: Group, stub: Stub) -> None:
    """无筛查、无前账、非限流传输失败、失权、过期、失租、换模及未结账均不能降级。"""
    configure(group, stub)
    stub.inspect = inspect(stack, group, stub)
    with patch.object(group.app.state, "screening", None):
        _blocked(group)
    with patch.object(OutboundStore, "outbound", side_effect=BusinessError(Code.BUSY)):
        _blocked(group)
    assert int(stub.attempts) == 0 and not entries(stack, group)
    stub.status = 503
    _blocked(group)
    assert stub.attempts == 1 and paired(stack, group, stub)[-1].status == "failed"
    stub.status, stub.body = 200, b"{}"
    for fault in (Code.DENIED, Code.STALE, Code.JOB):
        _recheck(stack, group, stub, fault)
    _switch(stack, group, stub)
    _unfinished(stack, group, stub)
    print("阻断对照通过，实收", stub.attempts, "末笔仅前账", flush=True)


if __name__ == "__main__":
    with isolated() as temporary:
        if not _check(
            "拒绝降级", lambda: exercise(temporary, lambda g, s: barriers(temporary, g, s))
        ):
            raise SystemExit(1)
