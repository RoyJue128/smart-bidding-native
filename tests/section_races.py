# 在合成项目上并行改同一版，核验撤销来源、失租、删章和人工编辑保护。
# 只接收本次隔离栈的连接和成员标识，保留既有审计，不打印章节内容。
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import UUID, uuid4

import pytest

from apps.api.domain.authoring import Book, Section
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Rules
from apps.api.domain.workflow import Stage, States
from apps.api.repositories.database import Postgres, Unit


def _edit(book: Book, value: str) -> Book:
    root, old = book.sections
    new = replace(old, version=old.version + 1, human=value, confirmed=False)
    return replace(
        book, revision=book.revision + 1, task="", target="", job=None, sections=(root, new)
    )


def _race(db: Postgres, uid: UUID, peer: UUID, book: Book, states: States) -> Book:
    barrier = Barrier(2)

    def edit(actor: UUID) -> bool:
        try:
            with db.begin(actor) as tx:
                assert tx.authoring(book.project) == book
                barrier.wait(timeout=10)
                tx.save_authoring(_edit(book, "第一笔" if actor == uid else "第二笔"), states)
                tx.log(uuid4(), "章节保存", f"项目/{book.project}", "成功")
            return True
        except BusinessError as failure:
            assert failure.code == Code.STALE
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, (uid, peer))) == [False, True]
    with db.begin(uid) as tx:
        current = tx.authoring(book.project)
        assert current and current.revision == book.revision + 1
        assert current.sections[1].version == book.sections[1].version + 1
        assert (
            len(tx.section_versions(book.project, book.sections[1].id))
            == current.sections[1].version
        )
        return current


def _pending(tx: Unit, state: Book, states: States) -> Book:
    pending = replace(
        state, revision=state.revision + 1, task="chapter_draft", target=state.sections[1].id
    )
    request = uuid4()
    assert tx.before(request, state.basis) is None
    saved = tx.save_authoring(pending, states, request)
    assert saved.job
    tx.receipt(request, state.basis, {"job": saved.job})
    assert tx.before(request, state.basis) == {"job": saved.job}
    tx.transition(tx.job(saved.job), "running", "处理", 10)
    return saved


def _response(book: Book) -> Book:
    root, body = book.sections
    return replace(book, task="", target="", sections=(root, replace(body, draft="迟到的草稿")))


def _expired(db: Postgres, uid: UUID, pending: Book, states: States) -> None:
    assert pending.job
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(uid) as tx:
        job = tx.job(pending.job, True)
        tx.save_authoring(_response(pending), states)
        tx.conn.execute(
            "update public.async_jobs set lease_until=clock_timestamp() where id=%s", (job.id,)
        )
        tx.transition(job, "succeeded", "完成", 100)
    with db.begin(uid) as tx:
        assert tx.authoring(pending.project) == pending


def _invalidate(tx: Unit, state: Book, states: States) -> None:
    assert state.job
    history = state.sections[1].history[0]
    asset = state.nodes[1].assets[0]
    with tx.conn.transaction(force_rollback=True):
        tx.unindex("history", history.id)
        assert not tx.job(state.job).current
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_authoring_job(state.job, 2)
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            tx.save_authoring(_edit(state, "无效"), states)
    with tx.conn.transaction(force_rollback=True):
        tx.remove_entry(tx.entry("asset", asset.id))
        assert not tx.job(state.job).current
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            tx.save_authoring(_response(state), states)
    with tx.conn.transaction(force_rollback=True):
        tx.save_rules(Rules(revision=1))
        assert not tx.job(state.job).current
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            tx.save_authoring(_response(state), states)
    assert tx.authoring(state.project) == state and tx.job(state.job).current


def _retire(tx: Unit, state: Book, states: States) -> None:
    section = state.sections[1]
    prior = tx.section_versions(state.project, section.id)
    outline = (*states[:2], Stage.ACTIVE, Stage.REVIEW, *states[4:])
    without = replace(
        state, revision=state.revision + 1, nodes=state.nodes[:1], sections=state.sections[:1]
    )
    saved = tx.save_authoring(without, outline)
    assert prior and tx.section_versions(state.project, section.id) == prior
    reused = replace(
        state, revision=saved.revision + 1, sections=(state.sections[0], Section(section.id))
    )
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_authoring(reused, outline)
    assert tx.authoring(state.project) == saved
    assert tx.project(state.project).revision == saved.revision


def run_section_races(db: Postgres, uid: UUID, peer: UUID, book: Book, states: States) -> None:
    """用同组织两位合成成员和当前版本验证并发、失效与删除。失败抛异常。"""
    winner = _race(db, uid, peer, book, states)
    with db.begin(uid) as tx:
        pending = _pending(tx, winner, states)
    assert pending.job
    with db.begin(peer) as tx:
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_authoring_job(pending.job, 2)
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.save_authoring(_response(pending), states)
    _expired(db, uid, pending, states)
    with db.begin(uid) as tx:
        _invalidate(tx, pending, states)
    with db.begin(peer) as tx:
        edited = tx.save_authoring(_edit(pending, "人工修改"), states)
    with db.begin(uid) as tx:
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            tx.save_authoring(_response(pending), states)
        with pytest.raises(BusinessError, match="JOB_CONFLICT"):
            tx.renew_authoring_job(pending.job, 2)
        assert tx.authoring(edited.project) == edited and not tx.job(pending.job).current
        _retire(tx, edited, states)
