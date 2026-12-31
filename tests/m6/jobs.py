"""以真实重试接口让同一任务在同一项目版重领。控制 DOCX 和 PDF 两处返回时序。
独立读回私桶对象和持久任务，不能以页面轮询结果代替旧领取者退出证据。
"""

from hashlib import sha256

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.layouts import Artifact, Layout
from apps.api.domain.operations import PrivateStorage
from apps.api.domain.records import Job
from apps.api.repositories.database import Unit
from tests.m1.scenarios import JOBS
from tests.m2.leases import _state
from tests.m2.service import Group
from tests.m2.wire import Change, Receipt, read, request
from tests.m3.leases import _expire
from tests.m3.wire import wait
from tests.m6.probe import WAIT, Observed, Step
from tests.m6.records import bindings, events
from tests.m6.wire import JOB, Config, View, done, submit, view


def stored(group: Group, item: Change) -> Layout:
    """按同组织第二位成员读取本轮持久状态，版本、包号与任务绑定必须一致。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        current = tx.project(item.id)
        result = tx.layout(item.id)
        assert result and result.package == "1" and result.project == item.id
        assert result.revision == current.revision == item.revision
        assert result.job and tx.job(result.job).project == item.id
        if isinstance(item, View):
            assert list(current.states) == item.states
        if isinstance(item, Receipt):
            assert result.job == item.job
        return result


def payload(group: Group, artifact: Artifact) -> bytes:
    """仅在受控进程内核对本组织已绑定文件的原始字节、长度和哈希。"""
    with group.db.begin(group.peer_uid) as tx:
        actor = tx.actor
    assert artifact.key.startswith(f"orgs/{actor.org}/")
    storage: PrivateStorage = group.app.state.storage
    content = storage.read(actor, actor.org, artifact.key)
    assert len(content) == artifact.size and sha256(content).hexdigest() == artifact.digest
    return content


def _retry(group: Group, claim: Job) -> None:
    answer = group.first.post(f"{JOBS}/{claim.id}/retries", json=request(claim.revision))
    receipt = read(answer, Change, 202)
    assert (receipt.id, receipt.revision) == (claim.id, claim.revision + 1)


def _renew(group: Group, old: Job, active: Job) -> None:
    assert active.id == old.id and active.project == old.project
    assert active.revision == old.revision + 2 and not active.expired and active.current
    assert active.status == "running"
    for member, revision in ((group.peer_uid, active.revision), (group.account.uid, old.revision)):
        with pytest.raises(BusinessError), group.db.begin(member) as tx:
            assert isinstance(tx, Unit)
            tx.renew_layout_job(active.id, revision)
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Unit)
        assert tx.job_owner(active.id) == tx.actor
        tx.renew_layout_job(active.id, active.revision)
        assert tx.job(active.id).revision == active.revision


def reclaim(group: Group, probe: Observed, before: View, config: Config, step: Step) -> View:
    """让旧调用先在新租约内返回，再允许新调用完成。检查点和发布点分别覆盖。"""
    with probe.hold(step, 2) as gates:
        old, new = gates
        ticket = submit(group, before, config)
        assert old.entered.wait(WAIT)
        pending = stored(group, ticket)
        assert pending.status == ("processing" if step == "assemble" else "rendering")
        assert (pending.docx is None) == (step == "assemble")
        assert pending.proof is None and pending.pdf is None
        loading = view(group.peer, ticket)
        assert loading.status == "processing" and loading.job == ticket.job
        prior = _expire(group, ticket.job)
        _retry(group, prior)
        assert new.entered.wait(WAIT)
        active = _state(group, ticket.job)[0]
        _renew(group, prior, active)
        assert stored(group, ticket) == pending
        before_files = bindings(group, pending)
        before_events = events(group, ticket.job)
        old.release.set()
        assert old.finished.wait(WAIT)
        assert _state(group, ticket.job)[0] == active and stored(group, ticket) == pending
        assert (
            bindings(group, pending) == before_files and events(group, ticket.job) == before_events
        )
        if pending.docx:
            payload(group, pending.docx)
    result = done(group, ticket)
    published = stored(group, result)
    assert published.docx and published.pdf and published.proof
    assert not pending.docx or pending.docx == published.docx
    assert wait(group.peer, ticket, JOB).revision == active.revision + 1
    assert stored(group, result) == published and len(bindings(group, published)) == 2
    assert events(group, ticket.job) == [("保存排版检查点", "成功"), ("排版复验", "成功")]
    return result


def _before_preview(group: Group, probe: Observed, before: View, config: Config) -> Job:
    probe.fault = "preflight"
    try:
        ticket = submit(group, before, config)
        failed = wait(group.first, ticket, JOB, "failed")
    finally:
        probe.fault = ""
    state = stored(group, ticket)
    assert state.status == "processing" and state.docx is state.pdf is None
    assert not bindings(group, state) and events(group, ticket.job) == [("排版复验", "失败")]
    return failed


def checkpoint(group: Group, probe: Observed, before: View, config: Config) -> View:
    """注入一次转换失败，确认重试未重新拼装，且再转换的字节与私桶检查点一致。"""
    calls = len(probe.sources)
    conversions = len(probe.converted)
    first = _before_preview(group, probe, before, config)
    assert len(probe.converted) == conversions and len(probe.sources) == calls + 1
    current = view(group.peer, Change(id=before.id, revision=before.revision + 1))
    assert current.job == first.id
    ticket = Receipt(id=before.id, revision=current.revision, job=first.id)
    probe.fault = "conversion"
    try:
        _retry(group, first)
        failed = wait(group.first, ticket, JOB, "failed")
    finally:
        probe.fault = ""
    state = stored(group, ticket)
    assert state.status == "rendering" and state.docx and not state.proof and not state.pdf
    assert payload(group, state.docx).startswith(b"PK")
    assert view(group.peer, ticket).job == ticket.job
    [identifier] = bindings(group, state)
    _retry(group, failed)
    result = done(group, ticket)
    assert stored(group, result).docx == state.docx
    assert len(probe.sources) == calls + 2 and probe.sources[-2] == probe.sources[-1]
    assert bindings(group, stored(group, result))[0] == identifier
    assert events(group, ticket.job) == [
        ("排版复验", "失败"),
        ("保存排版检查点", "成功"),
        ("排版复验", "失败"),
        ("排版复验", "成功"),
    ]
    assert probe.converted[conversions:] == [state.docx.digest, state.docx.digest]
    return result
