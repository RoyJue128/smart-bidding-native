# 复用本机各阶段的真实任务夹具，逐项验证外发用途和当前领取、文件、项目版本的关联。
# 不绑定模型。回调仅模拟发起及结账，候选、确认及审计仍走各自真实仓储。
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from apps.api.clients.storage import SupabaseStorage
from apps.api.domain.authoring import Section
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import DEFAULT_MODEL
from apps.api.domain.review import Report
from apps.api.repositories.database import Postgres
from scripts.dev.init_account import create_account
from scripts.dev.local_stack import Stack
from tests import test_export_rls as review
from tests import test_matching_rls as matching
from tests import test_sections_rls as sections
from tests import test_tender_rls as tender

EXTRACT = "tender-clause-extract"
SCAN = "consistency-and-placeholder-scan"
BRIEF = "supervisor-review-brief"


def _send(db: Postgres, uid: UUID, project: int, segment: str, skill: str) -> None:
    request = uuid4()
    for status in ("started", "succeeded"):
        with db.begin(uid) as tx:
            tx.outbound(request, project, skill, segment, status, DEFAULT_MODEL)


def _claim_expiry(db: Postgres, uid: UUID, task: int, project: int, segment: str) -> None:
    with db.begin(uid) as tx:
        tx.conn.execute(
            "update public.async_jobs set lease_until=clock_timestamp() where id=%s", (task,)
        )
        with pytest.raises(BusinessError, match=Code.JOB):
            tx.outbound(uuid4(), project, EXTRACT, segment, "started", DEFAULT_MODEL)
        tx.transition(tx.job(task, True), "queued", "重试", 10)
        tx.transition(tx.job(task, True), "running", "重领", 10)
        with pytest.raises(BusinessError, match=Code.JOB):
            tx.outbound(uuid4(), project, EXTRACT, segment, "started", DEFAULT_MODEL)
        assert tx.job(task).revision == 4


def _extract(stack: Stack, db: Postgres, uid: UUID, peer: UUID) -> None:
    with db.begin(uid) as tx:
        pending = tender._project(stack, tx)
        task = tender._claim(tx, pending)
        doc = pending.documents[0]
        segment = f"v2:s1:j{task}:l2:d{doc.id}:p1:b1"
        project = pending.project
        with pytest.raises(BusinessError, match=Code.STAGE):
            tx.outbound(
                uuid4(),
                project,
                "assistant-message",
                "v2:s1:j0:l0:d0:p1:b1",
                "started",
                DEFAULT_MODEL,
            )
        with pytest.raises(BusinessError, match=Code.DENIED):
            tx.outbound(
                uuid4(), project, EXTRACT, f"v2:s1:j{task}:l2:d0:p1:b1", "started", DEFAULT_MODEL
            )
    with pytest.raises(BusinessError, match=Code.DENIED):
        _send(db, peer, project, segment, EXTRACT)
    _send(db, uid, project, segment, EXTRACT)
    _claim_expiry(db, uid, task, project, segment)
    _send(db, uid, project, segment.replace(":l2:", ":l4:"), EXTRACT)
    with db.begin(uid) as tx:
        rows = tx.conn.execute(
            """select doc_id,doc_revision,input_revision,stage_no from public.llm_outbound_logs
            where org_id=%s and project_id=%s""",
            (tx.actor.org, project),
        ).fetchall()
        assert rows == [(doc.id, doc.file_revision, 2, 1)] * 4
        tx.transition(tx.job(task, True), "cancelled", "取消", 10)
    with pytest.raises(BusinessError, match=Code.JOB):
        _send(db, uid, project, segment.replace(":l2:", ":l4:"), EXTRACT)


def _match(stack: Stack, db: Postgres, uid: UUID) -> None:
    with db.begin(uid) as tx:
        source = matching._prepare(stack, tx)
        pending = matching._claim_matching(tx, matching._state(source))
        assert pending.job
        segment = f"v{pending.revision}:s2:j{pending.job}:l2:d0:p1:b1"
    for skill in ("gap-remediation-advisor", "deviation-table-draft"):
        _send(db, uid, pending.project, segment, skill)
    with pytest.raises(BusinessError, match=Code.DENIED):
        _send(db, uid, pending.project, segment, SCAN)


def _writing(stack: Stack, db: Postgres, uid: UUID) -> None:
    with db.begin(uid) as tx:
        book, child, _ = sections._prepare(stack, tx)
        outline = sections._claim(tx, replace(book, task="outline_plan"), sections.OUTLINE)
        assert outline.job
    _send(
        db, uid, book.project, f"v{book.revision}:s3:j{outline.job}:l2:d0:p1:b1", "outline-planner"
    )
    with db.begin(uid) as tx:
        result = replace(
            outline,
            task="",
            nodes=(*outline.nodes, child),
            sections=(*outline.sections, Section(child.id)),
        )
        ready = sections._publish_book(tx, result, sections.OUTLINE)
        writing = tx.save_authoring(
            replace(ready, revision=ready.revision + 1, job=None), sections.WRITING
        )
        task = replace(
            writing, revision=writing.revision + 1, task="chapter_draft", target=child.id
        )
        draft = sections._claim(tx, task, sections.WRITING)
        assert draft.job
    for skill in ("section-draft-writer", SCAN):
        _send(db, uid, task.project, f"v{draft.revision}:s4:j{draft.job}:l2:d0:p1:b1", skill)


def _review(stack: Stack, db: Postgres, uid: UUID) -> None:
    storage = SupabaseStorage(stack.storage, stack.token("service_role"))
    layout = review._confirmed(stack, db, uid, storage)
    assert layout.proof
    raw = Report(layout.project, layout.revision, layout.package, layout.proof.digest, layout.basis)
    with db.begin(uid) as tx:
        state = tx.save_review(raw, review.REVIEW, uuid4())
        review._claim(tx, state)
        assert state.job
    for skill in (BRIEF, SCAN):
        _send(db, uid, state.project, f"v{state.revision}:s6:j{state.job}:l2:d0:p1:b1", skill)
    with db.begin(uid) as tx:
        job = tx.job(state.job, True)
        ready = tx.save_review(
            replace(state, status="ready", issues=review.ISSUES, brief="合成"), review.REVIEW
        )
        tx.transition(job, "succeeded", "完成", 100)
        waived = review._waive(tx, ready)
        queued = replace(waived, status="exporting", job=None, formats=("pdf",))
        export = tx.save_review(queued, review.REVIEW, uuid4())
        review._claim(tx, export)
        assert export.job
    with pytest.raises(BusinessError, match=Code.DENIED):
        _send(db, uid, export.project, f"v{export.revision}:s6:j{export.job}:l2:d0:p1:b1", BRIEF)


def run_outbound_jobs(stack: Stack) -> None:
    """输入临时栈，核对七项技能和超期、错阶段、导出任务的拒绝。失败抛错。"""
    admin = create_account(stack)
    other = create_account(stack, administrator=admin)
    db = Postgres(stack.database)
    with db.begin(admin.uid) as tx:
        tx.save_mode(False, 1)
    _extract(stack, db, admin.uid, other.uid)
    _match(stack, db, admin.uid)
    _writing(stack, db, admin.uid)
    with db.begin(admin.uid) as tx:
        records = tx.records(True, 1)
        assert len(records) == 14
    # 阶段五的实物夹具要求历史检索只有一个命中，使用独立合成组织。
    reviewer = create_account(stack)
    with db.begin(reviewer.uid) as tx:
        tx.save_mode(False, 1)
    _review(stack, db, reviewer.uid)
    with db.begin(reviewer.uid) as tx:
        final = tx.records(True, 1)
        assert len(final) == 4 and len({r.action for r in records + final}) == 7
    print("outbound seven skills, active leases, version and export separation passed")
