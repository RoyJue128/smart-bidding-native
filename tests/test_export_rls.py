# 在临时库用真实正式件验证冻结、租约、组织隔离和归档副本独立性。
# 报告是合成的端口输入。审查规则由服务测试，绝不读取客户文件或输出正文。
from dataclasses import replace
from hashlib import sha256
from uuid import UUID, uuid4

import pytest

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.clients.documents.finalize import LocalFinalizer
from apps.api.clients.documents.parse import WORD, LocalDocuments
from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.clients.storage import SupabaseStorage
from apps.api.domain.errors import BusinessError
from apps.api.domain.layouts import Layout, LayoutConfig
from apps.api.domain.review import (
    FORMATS,
    KINDS,
    FinalFiles,
    Issue,
    Notice,
    Publication,
    Report,
    Reviews,
)
from apps.api.domain.workflow import advance, start
from apps.api.repositories.database import Postgres, Unit
from apps.api.repositories.exports import check_formats
from apps.api.services.catalog import Tools
from apps.api.services.library_tasks import dispatch
from scripts.dev.init_account import create_account
from scripts.dev.local_stack import Stack, isolated
from tests.export_lease import verify_reclaim
from tests.test_layout_rls import (
    ACTIVE,
    FIVE,
    _checkpoint,
    _content,
    _input,
    _queue,
    _resume,
    _store,
)
from tests.test_library_rls import _count

REVIEW = start(FIVE, 6, human=True)
DONE = advance(REVIEW, 6, human=True, ready=True, published=True)
REASON = "已确认接受此风险"
ISSUES = tuple(
    Issue(str(i), k, "合成规则", "核对项", "red" if i == 0 else "green", 4)
    for i, k in enumerate(KINDS)
)


@pytest.mark.parametrize("formats", [(), ("pdf", "pdf"), ("csv",)])
def test_format_constraints(formats: tuple[str, ...]) -> None:
    with pytest.raises(BusinessError):
        check_formats(formats)


def _confirmed(stack: Stack, db: Postgres, uid: UUID, storage: SupabaseStorage) -> Layout:
    with db.begin(uid) as tx:
        assert isinstance(tx, Reviews)
        book = _input(stack, tx)
        queued = _queue(tx, book, LayoutConfig(), ACTIVE)
    source = _content(book)
    word = LocalRenderer().assemble(source)
    with db.begin(uid) as tx:
        checkpoint = _checkpoint(tx, storage, queued, word)
    ready = _resume(db, uid, storage, checkpoint, source)
    with db.begin(uid) as tx:
        return tx.save_layout(replace(ready, status="confirmed", revision=ready.revision + 1), FIVE)


def _claim(tx: Unit, state: Report) -> None:
    assert state.job
    new = tx.job(state.job, True)
    assert new.current
    tx.transition(new, "running", "开始", 10)
    tx.renew_review_job(new.id, new.revision + 1)
    with pytest.raises(BusinessError):
        tx.renew_review_job(new.id, new.revision)


def _scan(tx: Unit, layout: Layout) -> Report:
    assert layout.proof
    raw = Report(layout.project, layout.revision, layout.package, layout.proof.digest, layout.basis)
    task = tx.save_review(raw, REVIEW, uuid4())
    assert task.job and task.review == task.job and tx.layout(task.project) == layout
    _claim(tx, task)
    claim = tx.job(task.job, True)
    ready = tx.save_review(replace(task, status="ready", issues=ISSUES, brief="合成简报"), REVIEW)
    tx.transition(claim, "succeeded", "扫描完成", 100)
    assert tx.review(task.project, True) == ready
    return ready


def _waive(tx: Unit, state: Report) -> Report:
    assert state.review
    with pytest.raises(BusinessError):
        tx.waive(state.project, state.revision, state.review, "0", "确认 接受此风险", uuid4())
    request = uuid4()
    decision = tx.waive(state.project, state.revision, state.review, "0", REASON, request)
    tx.log(request, "豁免", f"项目/{state.project}", "成功")
    current = replace(state, waivers=(decision,))
    assert tx.review(state.project) == current
    return current


def _queue_export(tx: Unit, layout: Layout, formats: tuple[str, ...]) -> Report:
    previous = _waive(tx, _scan(tx, layout))
    ready = _scan(tx, layout)
    assert previous.review != ready.review and not ready.waivers
    with pytest.raises(BusinessError):
        tx.save_review(
            replace(previous, status="exporting", job=None, formats=formats), REVIEW, uuid4()
        )
    with pytest.raises(BusinessError):
        tx.save_review(
            replace(ready, status="exporting", job=None, formats=formats), REVIEW, uuid4()
        )
    waived = _waive(tx, ready)
    state = tx.save_review(
        replace(waived, status="exporting", job=None, formats=formats), REVIEW, uuid4()
    )
    assert state.job and state.job != state.review
    _claim(tx, state)
    return state


def _final_files(tx: Unit, storage: SupabaseStorage, state: Report) -> FinalFiles:
    layout = tx.layout(state.project)
    assert layout and layout.docx
    raw = storage.read(tx.actor, tx.actor.org, layout.docx.key)
    assert sha256(raw).hexdigest() == layout.docx.digest
    (w,) = state.waivers
    notices = (Notice(w.issue, state.issues[0].title, w.reason, w.alias, w.at),)
    adapter = LocalFinalizer()
    files = adapter.finalize(raw, notices)
    evidence = adapter.inspect(files.docx, files.pdf, notices)
    assert len(evidence.checks) == 12 and "noDraft" in evidence.checks
    return files


def _candidate(tx: Unit, storage: SupabaseStorage, state: Report, files: FinalFiles) -> Report:
    outputs = {"docx": (files.docx, WORD), "pdf": (files.pdf, "application/pdf")}
    publications = tuple(
        Publication(fmt, _store(tx, storage, *outputs[fmt])) for fmt in state.formats
    )
    return replace(state, status="published", files=publications)


def _expired(db: Postgres, uid: UUID, candidate: Report) -> None:
    assert candidate.job
    with pytest.raises(BusinessError, match="JOB_CONFLICT"), db.begin(uid) as tx:
        job = tx.job(candidate.job, True)
        tx.save_review(candidate, DONE)
        tx.log(uuid4(), "定稿", f"项目/{candidate.project}", "成功")
        tx.conn.execute(
            "update public.async_jobs set lease_until=clock_timestamp() where id=%s", (job.id,)
        )
        tx.transition(job, "succeeded", "完成", 100)
    with db.begin(uid) as tx:
        assert tx.project(candidate.project).revision == candidate.revision
        assert not tx.conn.execute(
            "select id from public.export_snapshots where job_id=%s", (candidate.job,)
        ).fetchone()
        assert not tx.conn.execute(
            "select id from public.audit_logs where action='定稿'"
        ).fetchone()


def _publish(tx: Unit, state: Report) -> Report:
    assert state.job
    job = tx.job(state.job, True)
    with pytest.raises(BusinessError):
        tx.save_review(replace(state, files=state.files[:-1]), DONE)
    result = tx.save_review(state, DONE)
    tx.transition(job, "succeeded", "完成", 100)
    tx.log(uuid4(), "定稿", f"项目/{state.project}", "成功")
    assert result.snapshot and tx.review(result.project) == result
    assert tx.project(state.project).revision == state.revision + 1
    assert not tx.entries("history")[-1].project
    for (file_id,) in tx.conn.execute("select file_id from private.export_objects"):
        assert isinstance(file_id, int)
        with pytest.raises(BusinessError, match="FORBIDDEN"):
            tx.file_object(file_id)
    with pytest.raises(BusinessError):
        tx.save_review(state, DONE)
    return result


def _archive(tx: Unit, storage: SupabaseStorage, state: Report) -> int:
    fmt = "pdf" if "pdf" in state.formats else "docx"
    original = next(f.artifact for f in state.files if f.format == fmt)
    data = storage.read(tx.actor, tx.actor.org, original.key)
    assert sha256(data).hexdigest() == original.digest and len(data) == original.size
    request = uuid4()
    fingerprint = sha256(str((state.project, state.snapshot)).encode()).hexdigest()
    assert tx.before(request, fingerprint) is None
    copy = Publication(fmt, _store(tx, storage, data, WORD if fmt == "docx" else "application/pdf"))
    assert original.key != copy.artifact.key
    args = (state.project, state.revision + 1, "submitted", state.snapshot)
    with pytest.raises(BusinessError):
        tx.archive_project(*args, Publication(fmt, original), request)
    result = tx.archive_project(*args, copy, request)
    tx.log(request, "归档", f"项目/{state.project}", "成功")
    assert result.history and result.job and result.revision == state.revision + 2
    receipt = {"history": result.history, "job": result.job, "revision": result.revision}
    tx.receipt(request, fingerprint, receipt)
    assert tx.before(request, fingerprint) == receipt
    with pytest.raises(BusinessError):
        tx.before(request, "b" * 64)
    assert tx.job(result.job).kind == "history_parse"
    with pytest.raises(BusinessError):
        tx.archive_project(*args, copy, request)
    item = tx.entry("history", result.history)
    assert item.project == state.project and item.job == result.job
    assert item.source == "system_archive" and item.outcome == "submitted" and not item.sanitized
    assert tx.file_object_for_entry(item)[1] == copy.artifact.key
    assert tx.conn.execute(
        "select count(*) from public.async_jobs where history_id=%s", (item.id,)
    ).fetchone() == (1,)
    return item.id


def _foreign(tx: Unit, state: Report) -> None:
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.review(state.project)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.legacy_entities(state.project)
    assert not tx.conn.execute("select 1 from public.export_snapshots").fetchone()
    assert not tx.conn.execute("select 1 from public.review_decisions").fetchone()
    assert not tx.conn.execute("select 1 from private.export_objects").fetchone()


def _withdraw(db: Postgres, uid: UUID, storage: SupabaseStorage, history: int) -> None:
    with db.begin(uid) as tx:
        item = tx.entry("history", history)
        actor = tx.actor
        peer = tx.new_project("合成对照项目", None)
        assert item.job and item.project and item.submitted_at is None
        assert not tx.legacy_entities(peer) and _count(tx, item) == 0
    dispatch(db, actor, Tools(storage, LocalDocuments(), LocalEmbeddings()), item.job)
    with db.begin(uid) as tx:
        assert tx.job(item.job).status == "succeeded"
        ready = tx.entry("history", history, True)
        assert ready.sanitized and ready.status == "ready" and _count(tx, ready) > 0
        assert ready.title in tx.legacy_entities(peer)
        assert not tx.legacy_entities(item.project)
        assert "合成历史" not in tx.legacy_entities(peer)
        tx.remove_entry(ready)
        assert not tx.legacy_entities(peer) and _count(tx, ready) == 0


def _case(stack: Stack, db: Postgres, storage: SupabaseStorage, formats: tuple[str, ...]) -> None:
    uid = create_account(stack).uid
    layout = _confirmed(stack, db, uid, storage)
    with db.begin(uid) as tx:
        task = _queue_export(tx, layout, formats)
    with db.begin(uid) as tx:
        candidate = _candidate(tx, storage, task, _final_files(tx, storage, task))
    if formats == FORMATS:
        verify_reclaim(db, uid, candidate, DONE)
    _expired(db, uid, candidate)
    with db.begin(uid) as tx:
        state = _publish(tx, candidate)
    with db.begin(create_account(stack).uid) as tx:
        _foreign(tx, state)
    with db.begin(uid) as tx:
        assert tx.review(state.project) == state
        history = _archive(tx, storage, state)
    _withdraw(db, uid, storage, history)
    with db.begin(uid) as tx:
        assert tx.review(state.project) == state
        for file in state.files:
            raw = storage.read(tx.actor, tx.actor.org, file.artifact.key)
            assert sha256(raw).hexdigest() == file.artifact.digest
        other = tx.new_project("独立中止对照", None)
        before = tx.entries("history")
        abandoned = tx.archive_project(other, 1, "abandoned", None, None, uuid4())
        assert not abandoned.history and not abandoned.job and tx.entries("history") == before
        assert tx.project(other).status == "abandoned"


def run_export_rls(stack: Stack) -> None:
    """输入一次性栈，验证真实私桶文件、终审和归档隔离。任一条件失败抛错。"""
    db = Postgres(stack.database)
    storage = SupabaseStorage(stack.storage, stack.token("service_role"))
    for choice in (("docx",), ("pdf",), FORMATS):
        _case(stack, db, storage, choice)
        print("M7", choice, "publication, lease rollback, RLS, archive passed", flush=True)


if __name__ == "__main__":
    with isolated() as temporary:
        temporary.migrate()
        run_export_rls(temporary)
