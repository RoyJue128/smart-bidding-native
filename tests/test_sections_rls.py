# 只在隔离的本机数据库验证章节与版本归属、证据有效性和旧任务拒绝。
# 不接触客户资料，不输出人工正文、草稿、向量或账号。
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest

from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.domain.authoring import Authoring, Book, Node, Section, Snapshot
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import Entry, Hit
from apps.api.domain.matches import Evidence, Material
from apps.api.domain.records import Project
from apps.api.domain.workflow import Stage, States, advance, authorize, start
from apps.api.repositories.database import Postgres, Unit
from apps.api.repositories.section_changes import validate_book, validate_publish
from apps.api.repositories.sections import _check_stage
from scripts.dev.init_account import Account, create_account
from scripts.dev.local_stack import Stack, isolated
from tests.section_races import run_section_races
from tests.test_library_rls import _index, _key, _new
from tests.test_matching_rls import _state
from tests.test_tender_rls import _project, _publish, _review

STAGE_TWO = (Stage.CONFIRMED, Stage.CONFIRMED, Stage.OPEN, Stage.LOCKED, Stage.LOCKED, Stage.LOCKED)
OUTLINE = (*STAGE_TWO[:2], Stage.ACTIVE, *STAGE_TWO[3:])
WRITING = (*STAGE_TWO[:2], Stage.CONFIRMED, Stage.ACTIVE, *STAGE_TWO[4:])
ORIGINAL = "  合成检查\r\n第二段\n  "
ROOT = Node("root", "", "技术方案", mandatory=True)
CHILD = Node("child", "root", "响应")
BASE = Book(1, 1, "2", "e" * 64, (ROOT, CHILD), (Section("root"), Section("child")))


def test_section_constraints() -> None:
    sql = Path("db/schema/09_sections.sql").read_text()
    for table in (
        "public.bid_sections",
        "public.bid_section_versions",
        "private.section_snapshots",
        "private.section_bindings",
    ):
        assert f"alter table {table} enable row level security" in sql
    assert "unique(org_id,section_id,version)" in sql
    assert "foreign key(org_id,project_id,parent_id)" in sql
    assert "private.isolate('public.bid_section_versions',true)" in sql
    assert "human_content text" in sql and "ai_draft_content text" in sql


def test_review_flags_do_not_grant_access() -> None:
    # 仅校验端口能接受领域的六状态，不在实库夹具中生成待复核状态。
    for fifth in (Stage.OPEN, Stage.ACTIVE):
        current = Project(
            1, "合成项目", 1, "drafting", 5, None, (*((Stage.CONFIRMED,) * 4), fifth, Stage.LOCKED)
        )
        supplied = (*WRITING[:4], Stage.REVIEW, Stage.REVIEW)
        _check_stage(current, BASE, supplied)
        for stage in (5, 6):
            with pytest.raises(BusinessError, match="STAGE_CONFLICT"):
                authorize(supplied, stage)


def test_tree_and_job_authority() -> None:
    for nodes in ((CHILD, ROOT), (ROOT, ROOT), (ROOT, replace(CHILD, parent="child"))):
        with pytest.raises(BusinessError):
            validate_book(replace(BASE, nodes=nodes), None)
    plan = replace(BASE, task="outline_plan", job=1)
    with pytest.raises(BusinessError):
        validate_publish(plan, replace(BASE, job=1, nodes=(replace(ROOT, title="更改"), CHILD)))
    old = replace(BASE, job=1, task="chapter_draft", target="child")
    for field in (Section("child", 1, "禁止"), Section("child", confirmed=True)):
        with pytest.raises(BusinessError):
            validate_publish(old, replace(BASE, job=1, sections=(BASE.sections[0], field)))


def _prepare(stack: Stack, tx: Unit) -> tuple[Book, Node, Evidence]:
    initial = _publish(tx, _project(stack, tx))
    score, form = initial.clauses
    tender = _review(tx, replace(initial, clauses=(replace(score, table="scoring"), form)))
    model = LocalEmbeddings()
    vector = model.embed("关键词")
    asset = _index(tx, _new(tx), vector)
    local = tx.save_entry(Entry("history", "合成历史", "application/pdf"), _key(tx))
    history = _index(tx, local, vector)
    historic = Evidence("history", history.id, history.revision, 1)
    item = Material(asset.id, asset.revision, "commitment")
    matching = replace(_state(tender), status="confirmed", materials=(item,))
    tx.save_matching(matching, STAGE_TWO)
    assert tx.authoring(tender.project) is None
    assert tx.match_search(tender.project, matching.revision, "history", "关键词", vector, 3) == [
        Hit("history", history.id, history.revision, 0)
    ]
    root = replace(ROOT, anchor=form.id)
    child = replace(
        CHILD, scores=(score.id,), assets=(Evidence("asset", asset.id, asset.revision, 1),)
    )
    state = replace(
        BASE,
        project=tender.project,
        revision=matching.revision + 1,
        nodes=(root,),
        sections=(Section(root.id),),
    )
    return state, child, historic


def _claim(tx: Unit, book: Book, states: States) -> Book:
    saved = tx.save_authoring(book, states, uuid4())
    assert saved.job and replace(saved, job=None) == book
    claim = tx.job(saved.job, True)
    assert claim.current and claim.kind == book.task
    tx.transition(claim, "running", "处理", 10)
    tx.renew_authoring_job(saved.job, 2)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        tx.renew_authoring_job(saved.job, 1)
    return saved


def _publish_book(tx: Unit, result: Book, states: States) -> Book:
    assert result.job
    job = tx.job(result.job, True)
    saved = tx.save_authoring(result, states)
    tx.transition(job, "succeeded", "完成", 100)
    assert tx.authoring(saved.project) == result == saved
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_authoring(result, states)
    return saved


def _outline(tx: Unit, book: Book, child: Node) -> Book:
    plan = _claim(tx, replace(book, task="outline_plan"), OUTLINE)
    result = replace(
        plan, task="", nodes=(*plan.nodes, child), sections=(*plan.sections, Section(child.id))
    )
    for bad in (
        replace(child, scores=("unknown",)),
        replace(child, assets=(replace(child.assets[0], page=2),)),
    ):
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            tx.save_authoring(replace(result, nodes=(result.nodes[0], bad)), OUTLINE)
        assert tx.authoring(plan.project) == plan
    saved = _publish_book(tx, result, OUTLINE)
    assert tx.section_versions(saved.project, child.id) == ()
    return tx.save_authoring(replace(saved, revision=saved.revision + 1, job=None), WRITING)


def _write(tx: Unit, book: Book, text: str) -> Book:
    section = book.sections[1]
    edited = replace(section, version=section.version + 1, human=text, confirmed=False)
    updated = replace(
        book,
        revision=book.revision + 1,
        sections=(book.sections[0], edited),
        task="",
        target="",
        job=None,
    )
    request = uuid4()
    saved = tx.save_authoring(updated, WRITING)
    tx.log(request, "章节保存", f"项目/{saved.project}", "成功")
    assert tx.conn.execute(
        """select count(*) from public.audit_logs
        where org_id=%s and request_id=%s""",
        (tx.actor.org, request),
    ).fetchone() == (1,)
    return saved


def _draft(tx: Unit, state: Book, history: Evidence) -> Book:
    first = _write(tx, state, ORIGINAL)
    chapter = first.sections[1]
    bad = replace(
        first,
        revision=first.revision + 1,
        sections=(first.sections[0], replace(chapter, human="改动")),
    )
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_authoring(bad, WRITING)
    pending = _claim(
        tx,
        replace(first, revision=first.revision + 1, task="chapter_draft", target=chapter.id),
        WRITING,
    )
    suggestion = replace(chapter, draft="合成建议", history=(history,), hints=("复核",))
    result = replace(pending, task="", target="", sections=(pending.sections[0], suggestion))
    changed = replace(suggestion, version=2, human="覆盖")
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        tx.save_authoring(replace(result, sections=(pending.sections[0], changed)), WRITING)
    saved = _publish_book(tx, result, WRITING)
    assert saved.sections[1].human == ORIGINAL and saved.sections[1].version == 1
    return saved


def _restore(tx: Unit, book: Book) -> Book:
    second = _write(tx, book, "第二版")
    versions = tx.section_versions(book.project, CHILD.id)
    assert versions[0] == Snapshot(1, ORIGINAL, sha256(ORIGINAL.encode()).hexdigest())
    assert len(versions) == 2 and versions[1].version == 2
    third = _write(tx, second, versions[0].text)
    history = tx.section_versions(book.project, CHILD.id)
    assert history == (*versions, replace(versions[0], version=3))
    confirmed = replace(third.sections[1], confirmed=True)
    checked = tx.save_authoring(
        replace(third, revision=third.revision + 1, sections=(third.sections[0], confirmed)),
        WRITING,
    )
    assert tx.section_versions(book.project, CHILD.id) == history
    matching = tx.matching(book.project)
    tender = tx.tender(book.project)
    assert matching and tender and matching.revision == tender.revision == checked.revision
    assert matching.status == "confirmed" and matching.basis == "a" * 64
    return checked


def _foreign(tx: Unit, book: Book) -> None:
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.authoring(book.project)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.section_versions(book.project, CHILD.id)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        tx.save_authoring(book, WRITING)
    row = tx.conn.execute("""select (select count(*) from public.bid_sections),
        (select count(*) from public.bid_section_versions),
        (select count(*) from private.section_snapshots),
        (select count(*) from private.section_bindings)""").fetchone()
    assert row == (0, 0, 0, 0)


def start_stage_five(stack: Stack, member: Account, project: int) -> int:
    """只在活动临时栈为已确认阶段四的同组织项目启动阶段五，返回项目新版本。前态不符拒绝。"""
    if (
        not isinstance(stack, Stack)
        or not stack.name.startswith("bid-local-")
        or len(stack._containers) != 3
    ):
        raise ValueError("需要本轮隔离栈。")
    with Postgres(stack.database).begin(member.uid) as tx:
        tx.rules(True)
        current = tx.project(project, True)
        prior = tx.authoring(project)
        if tx.actor.org != member.org_id or current.states != (
            (Stage.CONFIRMED,) * 4 + (Stage.OPEN, Stage.LOCKED)
        ):
            raise ValueError("请核对组织与阶段四确认状态。")
        if not prior or prior.task or prior.revision != current.revision:
            raise ValueError("请先确认本版章节。")
        states = start(current.states, 5, human=True)
        saved = tx.save_authoring(replace(prior, revision=prior.revision + 1, job=None), states)
        tx.log(uuid4(), "启动阶段五对照", f"项目/{project}", "成功")
        return saved.revision


def _control(stack: Stack, owner: Account, other: Account) -> None:
    db = Postgres(stack.database)
    with db.begin(owner.uid) as tx:
        book, child, _ = _prepare(stack, tx)
        active = _outline(tx, book, child)
        root = Section(active.nodes[0].id, 1, "合成标题", confirmed=True)
        text = Section(child.id, 1, ORIGINAL, confirmed=True)
        states = advance(WRITING, 4, human=True, ready=True)
        ready = tx.save_authoring(
            replace(active, revision=active.revision + 1, sections=(root, text)), states
        )
        versions = tx.section_versions(ready.project, child.id)
    with pytest.raises(BusinessError, match="FORBIDDEN"):
        start_stage_five(stack, other, ready.project)
    revision = start_stage_five(stack, owner, ready.project)
    with db.begin(owner.uid) as tx:
        current = tx.project(ready.project)
        assert current.revision == revision == ready.revision + 1
        assert current.states == start(states, 5, human=True)
        assert tx.section_versions(ready.project, child.id) == versions
        assert tx.authoring(ready.project) == replace(ready, revision=revision)
    with pytest.raises(ValueError):
        start_stage_five(stack, owner, ready.project)


def run_sections_rls(stack: Stack) -> None:
    """使用本轮临时栈创建两组合成组织，验证版本、授权和任务边界。失败抛异常。"""
    db = Postgres(stack.database)
    owner, foreign = create_account(stack), create_account(stack)
    with db.begin(owner.uid) as tx:
        assert isinstance(tx, Authoring)
        book, child, history = _prepare(stack, tx)
        approved = _outline(tx, book, child)
        current = _restore(tx, _draft(tx, approved, history))
    with db.begin(foreign.uid) as tx:
        _foreign(tx, current)
    _control(stack, foreign, owner)
    peer = create_account(stack, administrator=owner)
    run_section_races(db, owner.uid, peer.uid, current, WRITING)
    print("M5 section RLS, stage lineage, history references, draft isolation, rollback passed")


if __name__ == "__main__":
    with isolated() as temporary:
        temporary.migrate()
        run_sections_rls(temporary)
