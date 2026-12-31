# 用纯合成的上下版检查旧成果延续、重新计算和补遗待核。
# 替代仓储读写端口，不启动数据库、解析器或模型。
from dataclasses import replace
from uuid import UUID

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.matches import Matching
from apps.api.domain.tenders import Delta, Tender
from apps.api.domain.workflow import States
from apps.api.repositories.section_changes import validate_book
from apps.api.repositories.tenders import _validate
from tests.test_batch_fallback_storage import (
    BOOK,
    DOC,
    FINDING,
    MATCH,
    ROW,
    STATES,
    TENDER,
    _Claims,
)


class _Projection(_Claims):
    def tender(self, project: int, lock: bool = False) -> Tender:
        return TENDER

    def save_tender(
        self, state: Tender, states: States, request: UUID | None = None, kind: str = ""
    ) -> Tender:
        return state

    def _previous_match(self, project: int) -> Matching:
        marked = replace(FINDING, fallback=True, advice="合成")
        return replace(MATCH, status="ready", findings=(marked,))


def test_advice_may_be_carried_or_recomputed_but_not_forged() -> None:
    unit = _Projection("match_recalculate")
    active = unit._previous_match(1)
    confirmed = replace(active, status="confirmed", revision=4, job=None)
    assert unit._advance_match(confirmed, STATES, None) == confirmed
    recomputed = replace(confirmed, findings=(FINDING,), rule_version=2)
    assert unit._advance_match(recomputed, STATES, None) == recomputed
    for wrong in (
        replace(confirmed, findings=(replace(active.findings[0], fallback=False),)),
        replace(confirmed, rule_version=2),
        replace(confirmed, basis="f" * 64),
    ):
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            unit._advance_match(wrong, STATES, None)


def test_carry_or_reset_chapter_suggestion_as_a_unit() -> None:
    first = replace(BOOK.sections[0], draft="合成", fallback=True)
    book = replace(BOOK, task="", target="", fallback=True, sections=(first, BOOK.sections[1]))
    newer = replace(book, revision=4, job=None)
    validate_book(newer, book)
    validate_book(replace(BOOK, revision=6, task="outline_plan", target="", job=None), book)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        validate_book(
            replace(newer, sections=(replace(first, fallback=False), BOOK.sections[1])), book
        )


def test_waiting_addendum_cannot_switch_active_clauses() -> None:
    doc = replace(DOC, id=2, file_id=2, kind="addendum")
    added = replace(ROW, id="d2-1", document=2, fallback=True)
    old = replace(TENDER, status="updating", documents=(DOC, doc))
    pending = replace(old, status="review_delta", changes=(Delta("uncertain", None, added),))
    _validate(pending, old)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        _validate(replace(pending, clauses=(added,)), old)


def test_unrelated_claim_cannot_supply_clauses() -> None:
    pending = replace(TENDER, status="decomposing", clauses=())
    _Claims("tender_package")._check_publish(TENDER, pending)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        _Claims("match_recalculate")._check_publish(TENDER, pending)
