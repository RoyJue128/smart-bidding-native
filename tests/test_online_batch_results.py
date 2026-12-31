"""串联真实服务、本机规则和回环技能，检查每次回退只影响自身成果。
任务只读合成授权输入。结果经快照序列化后按正常服务视图回读。
"""

import json
from dataclasses import asdict, replace
from hashlib import sha256
from unittest.mock import MagicMock, patch

import pytest
from pydantic import TypeAdapter

from apps.api.clients.offline import OfflineAdvisor, OfflineAuthor, OfflineReviewer
from apps.api.domain.authoring import Book, Node, Section
from apps.api.domain.errors import BusinessError
from apps.api.domain.matches import Matching
from apps.api.domain.review import Issue, Report
from apps.api.services import (
    author_state,
    author_suggestions,
    author_views,
    match_tasks,
    match_views,
    review_files,
    review_views,
)
from apps.api.services.outbound import completed
from apps.api.services.skill_calls import Summary, Writing
from tests.deepseek_stub import deepseek_stub
from tests.m1.fixtures import ACTOR
from tests.test_online_batch_retry import NOTICE, _fail
from tests.test_online_service import PROJECT
from tests.test_online_service_gate import JOB, RED, task
from tests.test_online_service_semantics import NODE, TENDER
from tests.test_online_tender_scope import MATCHED, SCREEN

ROOT = Node("r-d2-1", "", "综合响应", anchor="d2-1", mandatory=True)
HUMAN = Section(NODE.id, 1, "人工稿", confirmed=True)
BOOK = Book(1, 7, "1", "basis", (ROOT, NODE), (Section(ROOT.id), HUMAN), target=NODE.id)


def _context() -> MagicMock:
    ctx = MagicMock()
    ctx.source.tender = TENDER
    ctx.matched = MATCHED
    ctx.fixed = (ROOT,)
    ctx.assets = ()
    ctx.scores = NODE.scores
    ctx.states = PROJECT.states
    return ctx


@pytest.mark.parametrize("position", [1, 2])
def test_advice_is_bound_to_one_item_only(position: int) -> None:
    gap = replace(RED, anchor_id=TENDER.clauses[0].id)
    deviation = replace(
        RED, id="b", anchor_id=TENDER.clauses[1].id, rule="POWER", missing=("powerW",)
    )
    state = replace(MATCHED, findings=(gap, deviation))
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        tools = match_tasks.Tools(None, OfflineAdvisor(), None, stub.client, SCREEN)
        claim = match_tasks.Claim(4, 9, state)
        _fail(stub, position, 200)
        with (
            patch.object(match_tasks, "_context", return_value=(state, TENDER, PROJECT)),
            patch.object(match_tasks, "_search", return_value=()),
        ):
            result = match_tasks._enrich(run.scope.db, ACTOR, tools, claim, MagicMock(), run)
        adapter = TypeAdapter(Matching)
        saved = adapter.validate_json(adapter.dump_json(result))
        rows = [match_views._finding(MagicMock(), f) for f in saved.findings]
        assert [row.fallback for row in rows] == [position == 1, position == 2]
        assert all(row.risk == "red" and row.advice and NOTICE not in row.advice for row in rows)
        assert saved.offer == state.offer and not saved.decisions
        assert stub.attempts == 2 and len(api.committed) == 4
        assert api.committed[2 * position - 1][4] == "rejected"


def test_legacy_author_basis_unchanged_and_real_marker_not_lost() -> None:
    matched = replace(MATCHED, findings=(RED,))
    legacy = asdict(replace(matched, revision=0, job=None))
    legacy["findings"][0].pop("fallback")
    previous = sha256(json.dumps(legacy, sort_keys=True, allow_nan=False).encode()).hexdigest()
    assert author_state._basis(matched) == previous
    assert (
        author_state._basis(replace(matched, findings=(replace(RED, fallback=True),))) != previous
    )


@pytest.mark.parametrize("rejected", [True, False])
def test_plan_replaces_only_current_result_marker(rejected: bool) -> None:
    ctx = _context()
    book = replace(
        BOOK, nodes=(ROOT,), sections=(Section(ROOT.id),), target="", fallback=not rejected
    )
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="outline_plan"), stage=3)
        if rejected:
            stub.body = b"{}"
        result = author_suggestions.plan(
            ctx, book, Writing(run, OfflineAuthor()), TENDER, MagicMock()
        )
        adapter = TypeAdapter(Book)
        ctx.book = adapter.validate_json(adapter.dump_json(result))
        with (
            patch.object(author_views, "load", return_value=ctx),
            patch.object(author_views, "fresh", return_value=True),
        ):
            view = author_views.outline(run.scope.db, ACTOR, 1, 7)
        assert view.fallback == rejected and view.nodes[0] == ROOT and len(view.nodes) > 1
        assert not any(s.human or s.confirmed for s in result.sections)
        assert api.committed[-1][4] == ("rejected" if rejected else "succeeded")


@pytest.mark.parametrize("position,status", [(1, 200), (1, 429), (2, 504), (2, 200), (0, 200)])
def test_draft_and_hints_share_only_this_chapters_warning(position: int, status: int) -> None:
    other = replace(BOOK.sections[0], fallback=True, draft="原有说明")
    book = replace(BOOK, sections=(other, replace(HUMAN, fallback=not position)), fallback=True)
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="chapter_draft"), stage=4)
        _fail(stub, position, status)
        ctx = _context()
        result = author_suggestions.draft(
            ctx, book, Writing(run, OfflineAuthor(), 2), TENDER, (), {}, MagicMock()
        )
        assert result.sections[0] == other and result.fallback
        adapter = TypeAdapter(Section)
        target = adapter.validate_json(adapter.dump_json(result.sections[1]))
        view = author_views._chapter(ctx, NODE, target)
        assert view.fallback == bool(position) and view.hints and view.draft
        assert view.human == HUMAN.human and view.confirmed and view.version == HUMAN.version
        assert NOTICE not in view.draft and NOTICE not in "".join(view.hints)
        assert stub.attempts == 2 and len(api.committed) == 4
        assert [r[4] == "succeeded" for r in api.committed[1::2]] == [position != 1, position != 2]


def test_reject_draft_keeps_previous_suggestion_and_skips_unrelated_scan() -> None:
    prior = replace(HUMAN, draft="上次已生成建议", hints=("上次的提示",))
    book = replace(BOOK, sections=(BOOK.sections[0], prior))
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="chapter_draft"), stage=4)
        stub.body = b"{}"
        result = author_suggestions.draft(
            _context(), book, Writing(run, OfflineAuthor(), 2), TENDER, (), {}, MagicMock()
        )
        assert result.sections[1] == replace(prior, fallback=True)
        assert stub.calls == ["section-draft-writer"] and api.committed[-1][4] == "rejected"


@pytest.mark.parametrize("position", [0, 1, 2])
def test_review_failure_preserves_red_rule_and_partner_skill(position: int) -> None:
    issue = Issue("i1", "consistency", "AMOUNT", "金额不一致", "red", 4)
    state = Report(1, 7, "1", "proof", "basis", review=4, fallback=not position)
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="review_scan"), stage=6)
        _fail(stub, position, 200)
        tools = review_files.Tools(
            MagicMock(),
            None,
            Writing(run, OfflineAuthor()),
            Summary(run, OfflineReviewer()),
            None,
            stub.client,
            SCREEN,
        )
        with patch.object(review_files, "scan", return_value=(issue,)):
            report = review_files.assess(MagicMock(), state, tools)
        adapter = TypeAdapter(Report)
        saved = adapter.validate_json(adapter.dump_json(report))
        view = review_views.view(PROJECT, saved, "ready")
        assert view.fallback == bool(position) and not view.canExport
        assert view.brief and view.issues[0].hint and view.issues[0].risk == "red"
        assert not report.waivers and not report.formats and not report.files
        assert NOTICE not in view.brief and (NOTICE in completed("终审", run)) == bool(position)
        assert stub.attempts == 2 and len(api.committed) == 4
        assert [r[4] == "succeeded" for r in api.committed[1::2]] == [position != 1, position != 2]


@pytest.mark.parametrize("status", [401, 503])
def test_transport_failure_never_replaces_model_draft(status: int) -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="chapter_draft"), stage=4)
        stub.status = status
        with pytest.raises(BusinessError):
            author_suggestions.draft(
                _context(), BOOK, Writing(run, OfflineAuthor(), 2), TENDER, (), {}, MagicMock()
            )
        assert stub.attempts == 1 and api.committed[-1][4] == "failed"
        assert not run.recovery.parts and BOOK.sections[1] == HUMAN
