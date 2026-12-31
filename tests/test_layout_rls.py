# 只在一次性栈验证本组织排版的文件、证明、续租与状态边界。所有资料均为合成。
# 检查点跨事务重读，证据由真实成品提取。日志不含文件、正文、账号与授权。
from dataclasses import replace
from hashlib import sha256
from uuid import UUID, uuid4

import pytest

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.clients.documents.parse import WORD
from apps.api.clients.storage import SupabaseStorage
from apps.api.domain.authoring import Book, Section
from apps.api.domain.errors import BusinessError
from apps.api.domain.layouts import (
    Artifact,
    Assembly,
    Comparison,
    Layout,
    LayoutConfig,
    Layouts,
    Proof,
    Segment,
)
from apps.api.domain.workflow import Stage, States, advance, start
from apps.api.repositories.database import Postgres, Unit
from apps.api.repositories.layouts import _proof
from scripts.dev.init_account import create_account
from scripts.dev.local_stack import Stack, isolated
from tests.test_library_rls import _key
from tests.test_sections_rls import WRITING, _outline, _prepare

FOUR = advance(WRITING, 4, human=True, ready=True)
ACTIVE = start(FOUR, 5, human=True)
FIVE = advance(ACTIVE, 5, human=True, ready=True)
REVIEW = (*FOUR[:4], Stage.ACTIVE, Stage.REVIEW)


def test_missing_font_fails_closed() -> None:
    state = Layout(1, 1, "1", "a" * 64, LayoutConfig(), status="ready")
    proof = Proof("b" * 64, (), ("glyphs",))
    with pytest.raises(BusinessError):
        _proof(replace(state, proof=proof))
    _proof(replace(state, proof=proof, status="blocked"))


def _input(stack: Stack, tx: Unit) -> Book:
    book, child, _ = _prepare(stack, tx)
    active = _outline(tx, book, child)
    items = (
        Section(active.nodes[0].id, 1, "合成文件", confirmed=True),
        Section(child.id, 1, "合成验证文本。", confirmed=True),
    )
    return tx.save_authoring(replace(active, revision=active.revision + 1, sections=items), FOUR)


def _queue(tx: Unit, book: Book, config: LayoutConfig, states: States) -> Layout:
    state = Layout(book.project, book.revision + 1, book.package, book.basis, config)
    saved = tx.save_layout(state, states, uuid4())
    assert saved.job and tx.layout(book.project) == saved
    job = tx.job(saved.job, True)
    assert job.current
    tx.transition(job, "running", "开始排版", 10)
    tx.renew_layout_job(job.id, job.revision + 1)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_layout_job(job.id, job.revision)
    return saved


def _content(book: Book) -> Assembly:
    items = []
    for node, section in zip(book.nodes, book.sections, strict=True):
        items.append(Segment(node.id, "heading", 0, 0, node.title))
        items.append(Segment(node.id, "paragraph", 1, 0, section.human))
    return Assembly("合成文档", "T01", book.package, LayoutConfig(), tuple(items), ())


def _store(tx: Unit, storage: SupabaseStorage, data: bytes, mime: str) -> Artifact:
    key = _key(tx)
    storage.put(tx.actor, key, data, mime)
    assert storage.read(tx.actor, tx.actor.org, key) == data
    return Artifact(key, sha256(data).hexdigest(), len(data))


def _checkpoint(tx: Unit, storage: SupabaseStorage, state: Layout, word: bytes) -> Layout:
    assert state.job
    docx = _store(tx, storage, word, WORD)
    job = tx.job(state.job, True)
    saved = tx.save_layout(replace(state, status="rendering", docx=docx), ACTIVE)
    tx.transition(job, "failed", "中断", 50)
    return saved


def _retry(tx: Unit, state: Layout) -> None:
    assert state.job and state.docx and tx.layout(state.project) == state
    job = tx.job(state.job, True)
    tx.transition(job, "queued", "重试", 50)
    tx.transition(tx.job(job.id, True), "running", "继续转换", 55)
    tx.renew_layout_job(state.job, job.revision + 2)


def _result(source: Assembly, word: bytes, pdf: bytes) -> Proof:
    evidence = LocalRenderer().inspect(word, pdf)
    assert evidence.segments == source.segments and len(evidence.checks) == 11
    comparisons = []
    for seg in evidence.segments:
        digest = sha256(seg.text.encode()).hexdigest()
        comparisons.append(
            Comparison(seg.section, seg.kind, seg.row, seg.column, digest, digest, 0, 0)
        )
    return Proof(sha256(pdf).hexdigest(), tuple(comparisons), (), evidence.actual_font)


def _publish(tx: Unit, state: Layout, proof: Proof) -> Layout:
    assert state.job
    job = tx.job(state.job, True)
    invalid = replace(proof, actual_font="")
    with pytest.raises(BusinessError):
        tx.save_layout(replace(state, proof=invalid), ACTIVE)
    # 只验证失败证明的无损存取。故障注入在回滚子事务内，不作为实际产物结论。
    with tx.conn.transaction(force_rollback=True):
        book = tx.authoring(state.project)
        assert book
        chapter = book.nodes[1]
        asset = chapter.assets[0]
        key = f"attachments:{chapter.id}:{asset.id}:{asset.revision}:{asset.page}"
        failed = replace(proof, failures=("attachments", key, "glyphs"), actual_font="")
        denied = replace(state, status="blocked", proof=failed)
        tx.save_layout(denied, ACTIVE)
        assert tx.layout(state.project) == denied
        with pytest.raises(BusinessError):
            tx.save_layout(replace(denied, status="confirmed", revision=state.revision + 1), FIVE)
    ready = tx.save_layout(replace(state, proof=proof), ACTIVE)
    tx.transition(job, "succeeded", "复验完成", 100)
    tx.log(uuid4(), "layout_render", f"project/{state.project}", "完成")
    return ready


def _advance(tx: Unit, state: Layout) -> Layout:
    assert tx.layout(state.project, True) == state
    done = replace(state, status="confirmed", revision=state.revision + 1)
    assert tx.save_layout(done, FIVE) == done
    assert tx.layout(state.project) == done
    assert tx.project(state.project).states == FIVE
    book = tx.authoring(state.project)
    assert book and book.revision == done.revision
    next_config = replace(done.config, line_height="1.75")
    with pytest.raises(BusinessError):
        _queue(tx, book, next_config, ACTIVE)
    return _queue(tx, book, next_config, REVIEW)


def _foreign(tx: Unit, state: Layout) -> None:
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.layout(state.project, True)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.save_layout(state, ACTIVE)
    assert not tx.conn.execute(
        "select 1 from public.layout_configs where project_id=%s", (state.project,)
    ).fetchone()
    assert not tx.conn.execute(
        "select 1 from private.layout_artifacts where job_id=%s", (state.job,)
    ).fetchone()


def _stale(tx: Unit, old: Layout) -> None:
    assert old.job
    book = tx.authoring(old.project)
    assert book
    newer = _queue(tx, book, LayoutConfig(), REVIEW)
    assert not tx.job(old.job).current
    with pytest.raises(BusinessError):
        tx.renew_layout_job(old.job, 2)
    with pytest.raises(BusinessError):
        tx.save_layout(
            replace(old, status="rendering", docx=Artifact(_key(tx), "e" * 64, 2)), REVIEW
        )
    assert tx.layout(old.project) == newer
    assert newer.job
    tx.conn.execute(
        "update public.async_jobs set lease_until=clock_timestamp() where id=%s", (newer.job,)
    )
    with pytest.raises(BusinessError):
        tx.renew_layout_job(newer.job, 2)
    with pytest.raises(BusinessError):
        tx.save_layout(
            replace(newer, status="rendering", docx=Artifact(_key(tx), "f" * 64, 2)), REVIEW
        )
    assert tx.layout(old.project) == newer


def _resume(
    db: Postgres, uid: UUID, storage: SupabaseStorage, state: Layout, source: Assembly
) -> Layout:
    with db.begin(uid) as tx:
        _retry(tx, state)
        assert state.docx
        word = storage.read(tx.actor, tx.actor.org, state.docx.key)
    pdf = LocalRenderer().render(word)
    proof = _result(source, word, pdf)
    pages = LocalRenderer().inspect(word, pdf).pages
    with db.begin(uid) as tx:
        file = _store(tx, storage, pdf, "application/pdf")
        final = replace(state, status="ready", pdf=file, pages=pages)
        return _publish(tx, final, proof)


def run_layout_rls(stack: Stack) -> None:
    """给定临时栈，验证双组织、失效及检查点恢复。失败抛错，不输出数据。"""
    db = Postgres(stack.database)
    storage = SupabaseStorage(stack.storage, stack.token("service_role"))
    owner, foreign = create_account(stack), create_account(stack)
    peer = create_account(stack, administrator=owner)
    with db.begin(owner.uid) as tx:
        assert isinstance(tx, Layouts)
        book = _input(stack, tx)
        assert tx.layout(book.project) is None
        state = _queue(tx, book, LayoutConfig(), ACTIVE)
    source = _content(book)
    word = LocalRenderer().assemble(source)
    with db.begin(peer.uid) as tx:
        assert state.job
        with pytest.raises(BusinessError):
            tx.renew_layout_job(state.job, 2)
    with db.begin(owner.uid) as tx:
        checkpoint = _checkpoint(tx, storage, state, word)
    ready = _resume(db, owner.uid, storage, checkpoint, source)
    with db.begin(foreign.uid) as tx:
        _foreign(tx, ready)
    with db.begin(owner.uid) as tx:
        queued = _advance(tx, ready)
        _stale(tx, queued)
        assert tx.conn.execute(
            "select count(*) from private.layout_artifacts where job_id=%s", (ready.job,)
        ).fetchone() == (2,)
        assert len(tx.section_versions(book.project, book.sections[0].id)) == 1
        assert tx.records(False, 1)
    print("M6 layout RLS, checkpoint, proof, confirmation, invalidation passed")


if __name__ == "__main__":
    with isolated() as temporary:
        temporary.migrate()
        run_layout_rls(temporary)
