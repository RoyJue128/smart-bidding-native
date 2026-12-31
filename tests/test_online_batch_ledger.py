"""服务层逐次核准闭账和回退。未签发、过期及其他请求的状态均不得借用。
注入发起人、设置、租约和审计故障，不记录任何正文。
"""

from collections.abc import Callable
from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from apps.api.clients.offline import OfflineAdvisor, OfflineAuthor, OfflineReviewer
from apps.api.domain.authoring import Book
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import BatchFallback, Outcome
from apps.api.domain.review import Report
from apps.api.services import author_tasks, match_tasks, review_files, review_tasks
from apps.api.services.outbound import EXTRACT, AccountingError, Ledger, completed
from apps.api.services.screening import bind
from tests.deepseek_stub import deepseek_stub
from tests.m1.fixtures import ACTOR
from tests.test_online_batch_retry import NOTICE
from tests.test_online_service import PROJECT, STATE
from tests.test_online_service_gate import JOB, task
from tests.test_online_tender_scope import MATCHED, SCREEN


@pytest.mark.parametrize(
    "status,code",
    [
        ("rejected", Code.OFFLINE),
        ("timeout", Code.BAD),
        ("failed", Code.OFFLINE),
        ("succeeded", Code.BAD),
        ("rejected", Code.BUSY),
        ("failed", Code.DENIED),
    ],
)
def test_terminal_must_match_failure(status: Outcome, code: Code) -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="tender_package"), stage=1)
        ledger = Ledger(run, EXTRACT, 1, refs=frozenset({"1"}))
        request = ledger.before(EXTRACT)
        ledger.finish(request, status)
        with pytest.raises(AccountingError):
            ledger.fallback(request, 1, ("1",), code)
        with pytest.raises(AccountingError):
            ledger.accept(())
        assert not run.recovery.refs and len(api.committed) == 2
        api.tx.log.assert_not_called()


@pytest.mark.parametrize(
    "fault",
    [
        "no_finish",
        "foreign",
        "replay",
        "batch",
        "empty",
        "duplicate",
        "unknown",
        "oversize",
        "late",
        "mode",
        "audit",
    ],
)
def test_only_current_claim_and_original_refs_may_recover(fault: str) -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="tender_addendum"), stage=1)
        rows = tuple(str(i) for i in range(1, 42))
        ledger = Ledger(run, EXTRACT, 1, refs=frozenset(rows))
        assert isinstance(ledger, BatchFallback)
        request = ledger.before(EXTRACT)
        if fault != "no_finish":
            ledger.finish(request, "rejected")
        if fault == "replay":
            ledger.fallback(request, 1, ("1",), Code.BAD)
        if fault == "late":
            api.tx.job.return_value = replace(api.tx.job.return_value, revision=11)
        if fault == "mode":
            api.tx.settings.return_value = replace(api.tx.settings.return_value, revision=3)
        if fault == "audit":
            api.tx.log.side_effect = BusinessError(Code.BAD)
        refs = {"empty": (), "duplicate": ("1", "1"), "unknown": ("91",), "oversize": rows}.get(
            fault, ("1",)
        )
        with pytest.raises(BusinessError):
            ledger.fallback(
                uuid4() if fault == "foreign" else request,
                2 if fault == "batch" else 1,
                refs,
                Code.BAD,
            )
        with pytest.raises(AccountingError):
            ledger.before(EXTRACT, 2)
        assert run.fallback_refs == ({"1"} if fault == "replay" else set())


def test_recovery_does_not_sign_next_request_or_rewrite_status() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="tender_package"), stage=1)
        ledger = Ledger(run, EXTRACT, 2, refs=frozenset({"9"}))
        request = ledger.before(EXTRACT)
        ledger.finish(request, "timeout")
        ledger.fallback(request, 1, ("9",), Code.OFFLINE)
        assert ledger.status == "timeout" and run.fallback_refs == {"9"}
        assert NOTICE in completed("本机拆解", run)
        api.tx.outbound.side_effect = BusinessError(Code.BUSY)
        with pytest.raises(BusinessError):
            ledger.before(EXTRACT, 2)
        with pytest.raises(AccountingError):
            ledger.accept(())
        assert [r[4] for r in api.committed] == ["started", "timeout"]


def test_missing_screening_stops_online_task_entry_points() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        db, online = run.scope.db, stub.client
        writer = author_tasks.Tools(OfflineAuthor(), None, online)
        match = match_tasks.Tools(None, OfflineAdvisor(), None, online)
        review = review_files.Tools(
            MagicMock(), None, OfflineAuthor(), OfflineReviewer(), None, online
        )
        scan = review_tasks.Claim(4, 9, ACTOR, Report(1, 7, "1", "proof", "basis"))
        missing: list[Callable[[], object]] = [
            lambda: match_tasks._route(db, ACTOR, match_tasks.Claim(4, 9, MATCHED), match),
            lambda: review_tasks._route(db, scan, review),
        ]
        for kind in ("outline_plan", "chapter_draft"):
            claim = author_tasks.Claim(4, 9, Book(1, 7, "1", "basis", task=kind))
            with pytest.raises(BusinessError) as error:
                author_tasks._route(db, ACTOR, writer, claim)
            assert error.value.code is Code.OFFLINE
        for route in missing:
            with pytest.raises(BusinessError) as error:
                route()
            assert error.value.code is Code.OFFLINE
        assert not api.committed and not stub.attempts


def test_gate_preserves_role_overlap_without_logging_project_terms() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        project = replace(PROJECT, title="核对")
        state = replace(STATE, tender_code="技术")
        screen = replace(SCREEN, private_names=lambda lines: ("核对", "合同"))
        bound, _ = bind(run, screen, project, state)
        gate = Ledger(bound, EXTRACT, 1)
        assert gate.private_names == ("核对", "合同")
        assert gate.project_terms == ("核对", "技术")
        assert run.private_names == run.project_terms == () and not api.committed
        assert all(word not in repr(bound) for word in (*gate.private_names, *gate.project_terms))
        api.tx.log.assert_not_called()
