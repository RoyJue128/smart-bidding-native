# 从业务写入核对六阶段状态，覆盖用户直写、补遗发布和规则重算。
# 仅替换事务和文件解析的边界，测试输入不含实际项目数据。
from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry, Library, Rules
from apps.api.domain.matches import (
    Decision,
    Evidence,
    Matches,
    Matching,
    Material,
    Offer,
    Parameter,
    Price,
)
from apps.api.domain.operations import FileObjects, JobOwners
from apps.api.domain.records import Database, Job, Project
from apps.api.domain.tenders import Clause, Document, Line, Package, Split, Tender
from apps.api.domain.workflow import Actor, Stage, States, advance, after_change, authorize
from apps.api.services import addenda, decisions, imports, matching, rules, tender_tasks, tenders
from apps.api.services.match_state import MATCH_JOB, load
from apps.api.services.tender_state import Inputs

ACTOR = Actor(UUID(int=1), 1, "测试")
REQUEST = UUID(int=2)
LINE = Line("1", "最高投标限价100万元", "第一章", "2.3", 1, (0.1, 0.1, 0.9, 0.2), "1", "1")
CLAUSE = Clause("d1-1", 1, LINE, "metadata", "", "100", "red", True, False, "rule", LINE.text, True)
DOC = Document(1, 1, 1, "primary_tender", "application/pdf", "a" * 64, 1)
ORIGINAL = Tender(
    5, 2, "ready", (DOC,), packages=(Package("1", "一包"),), package="1", clauses=(CLAUSE,)
)
OFFER = Offer((Price("设备", "1", "90"),))
FIRST = (Stage.CONFIRMED, Stage.OPEN) + (Stage.LOCKED,) * 4
SECOND = (Stage.CONFIRMED, Stage.CONFIRMED, Stage.OPEN) + (Stage.LOCKED,) * 3


class _Unit(Matches, Library, FileObjects, JobOwners):
    """只呈现服务使用的端口。"""


def _setup(states: States) -> tuple[Mock, Mock]:
    tx = Mock(spec=_Unit)
    tx.actor = ACTOR
    tx.before.return_value = None
    tx.job_owner.return_value = ACTOR
    tx.project.return_value = Project(5, "合成项目", 2, "drafting", 2, None, states)
    tx.tender.return_value = ORIGINAL
    tx.file_object.return_value = (1, "orgs/1/" + "a" * 32, 1)
    tx.rules.return_value = Rules()
    tx.matchable_projects.return_value = [5]
    tx.matching.return_value = None
    tx.save_matching.side_effect = _saved
    tx.save_tender.side_effect = lambda state, stages: state
    db = Mock(spec=Database)
    db.begin.side_effect = lambda uid: nullcontext(tx)
    if states[1] == Stage.CONFIRMED:
        calculated = matching.calculate(load(tx, 5, 2, 0), OFFER, ())
        tx.matching.return_value = replace(calculated, revision=2, status="confirmed")
    return db, tx


def _saved(state: Matching, states: States, request: UUID | None = None) -> Matching:
    return replace(state, job=7) if request else state


def _check(states: States, number: int, current: Stage = Stage.ACTIVE) -> None:
    assert states[:number] == (Stage.CONFIRMED,) * (number - 1) + (current,)
    assert states[number:] == (Stage.REVIEW,) * (6 - number)
    for target in range(number + 1, 7):
        with pytest.raises(BusinessError) as exc:
            authorize(states, target)
        assert exc.value.code == Code.STAGE
    if current == Stage.ACTIVE:
        confirmed = advance(states, number, human=True, ready=True)
        authorize(confirmed, number + 1)
        with pytest.raises(BusinessError):
            authorize(confirmed, number + 2)


@pytest.mark.parametrize("mode", ["single", "revoke"])
def test_clause_changes(mode: str) -> None:
    db, tx = _setup(FIRST)
    edits = {CLAUSE.id: "最高投标限价95万元"} if mode == "single" else {}
    result = tenders.confirm(db, ACTOR, 5, REQUEST, 2, mode, (CLAUSE.id,), edits)
    saved, states = tx.save_tender.call_args.args
    assert result["revision"] == saved.revision == 3
    assert saved.clauses != ORIGINAL.clauses
    _check(states, 1)


def test_unchanged_clause() -> None:
    db, tx = _setup(FIRST)
    response = tenders.confirm(
        db, ACTOR, 5, REQUEST, 2, "single", (CLAUSE.id,), {CLAUSE.id: LINE.text}
    )
    assert response["accepted"] == 0
    tx.save_tender.assert_not_called()


@pytest.mark.parametrize("pending", [False, True])
def test_addendum_publish_and_manual_resolution(pending: bool) -> None:
    db, tx = _setup(FIRST)
    supplement = replace(DOC, id=2, file_id=2, kind="addendum", digest="b" * 64)
    old = replace(ORIGINAL, documents=(DOC, supplement), status="updating", job=7)
    tx.tender.return_value = old
    tx.job.return_value = Job(7, 5, 2, "tender_addendum", "running", 10, "拆解", False, True)
    claim = tender_tasks.Claim(7, 2, tx.project.return_value, old, Rules().star_symbols)
    line = replace(
        LINE, text="第2.3条修改为限价95万元", action="replace", target="" if pending else "2.3"
    )
    extractor = Mock()
    extractor.extract.return_value = ()
    inputs = Inputs(Mock(), None, None, extractor)
    result = tender_tasks._process(claim, inputs, Split(1, old.packages, (line,)))
    tender_tasks._publish(db, ACTOR, claim, result)
    saved, states = tx.save_tender.call_args.args
    if pending:
        assert saved.status == "review_delta" and states == FIRST and saved.clauses == old.clauses
        tx.tender.return_value = saved
        addenda.resolve_change(db, ACTOR, 5, REQUEST, 2, "d2-1", "replace", CLAUSE.id)
        saved, states = tx.save_tender.call_args.args
    assert saved.status == "ready" and saved.clauses[0].id == "d2-1"
    assert saved.changes[0].before == CLAUSE and saved.documents == old.documents
    _check(states, 1)


@pytest.mark.parametrize("via_import", [False, True])
def test_prices_use_offer_facts(via_import: bool) -> None:
    db, tx = _setup(SECOND)
    updated = Offer((Price("设备", "2", "45"),))
    token = None
    if via_import:
        reader = Mock()
        reader.read.return_value = (
            ("itemName", "qty", "unitPriceWan", "role"),
            ("设备", "2", "45", "item"),
        )
        checked = imports.preview(
            db, ACTOR, 5, 2, 0, reader, "prices", "test.csv", "text/csv", "YQ=="
        )
        tx.save_matching.assert_not_called()
        assert checked.offer == updated
        token = checked.token
    result = imports.submit(db, ACTOR, 5, REQUEST, 2, 0, updated, token)
    saved, states = tx.save_matching.call_args.args
    assert result.revision == saved.revision and result.totals.totalWan == "90.00"
    _check(states, 2)


def test_parameters_only_and_first_write() -> None:
    offer = replace(OFFER, parameters=(Parameter("powerW", "500"),))
    db, tx = _setup(FIRST)
    imports.submit(db, ACTOR, 5, REQUEST, 2, 0, offer, None)
    assert (
        tx.save_matching.call_args.args[1] == (Stage.CONFIRMED, Stage.ACTIVE) + (Stage.LOCKED,) * 4
    )
    db, tx = _setup(SECOND)
    imports.submit(db, ACTOR, 5, REQUEST, 2, 0, offer, None)
    _check(tx.save_matching.call_args.args[1], 2)


def test_equivalent_price_does_not_invalidate_unstarted_stages() -> None:
    db, tx = _setup(SECOND)
    offer = Offer((Price("设备", "1.00", "90.0000"),), omitted_wan="0")
    imports.submit(db, ACTOR, 5, REQUEST, 2, 0, offer, None)
    assert Stage.REVIEW not in tx.save_matching.call_args.args[1]


@pytest.mark.parametrize("changed", [False, True])
def test_material_selection_is_compared_before_queue(changed: bool) -> None:
    db, tx = _setup(SECOND)
    tx.entry.return_value = Entry(
        "asset", "目录", "application/pdf", id=8, status="ready", pages=1, category="product"
    )
    tx.job.return_value = Job(7, 5, 1, MATCH_JOB, "queued", 0, "排队", False, True)
    chosen = (Material(8, 1, "catalog"),) if changed else ()
    receipt = matching.enqueue(db, ACTOR, 5, REQUEST, 2, 0, chosen)
    saved, states, request = tx.save_matching.call_args.args
    assert request == REQUEST and receipt["job"] == 7 and saved.materials == chosen
    if changed:
        _check(states, 2)
    else:
        assert Stage.REVIEW not in states


@pytest.mark.parametrize("limit", ["89", "96"])
def test_rule_recomputation_compares_findings(limit: str) -> None:
    db, tx = _setup(SECOND)
    tx.save_rules.side_effect = lambda value: setattr(tx.rules, "return_value", value)
    rules.save(db, ACTOR, REQUEST, Rules(limit_warn_pct=limit))
    saved, states = tx.save_matching.call_args.args
    assert saved.rule_version == 1
    if limit == "89":
        assert saved.status == "ready"
        _check(states, 2, Stage.REVIEW)
    else:
        assert saved.status == "confirmed" and states == SECOND


def test_initial_package_publish_opens_only_first_stage() -> None:
    db, tx = _setup((Stage.LOCKED,) * 6)
    original = replace(ORIGINAL, status="decomposing", clauses=(), job=7)
    tx.tender.return_value = original
    tx.job.return_value = Job(7, 5, 2, "tender_package", "running", 10, "拆解", False, True)
    claim = tender_tasks.Claim(7, 2, tx.project.return_value, original, Rules().star_symbols)
    extractor = Mock()
    extractor.extract.return_value = ()
    inputs = Inputs(Mock(), None, None, extractor)
    result = tender_tasks._process(claim, inputs, Split(1, original.packages, (LINE,)))
    tender_tasks._publish(db, ACTOR, claim, result)
    saved, states = tx.save_tender.call_args.args
    assert saved.clauses and states == (Stage.OPEN,) + (Stage.LOCKED,) * 5


def test_removed_evidence_changes_even_if_prices_stay_equal() -> None:
    db, tx = _setup(SECOND)
    source = Evidence("history", 8, 1, 1)
    old = tx.matching.return_value
    choice = Decision(old.findings[0].id, "referenced_history", "已查阅历史依据", source)
    tx.matching.return_value = replace(old, decisions=(choice,))
    tx.entry.side_effect = BusinessError(Code.DENIED)
    imports.submit(db, ACTOR, 5, REQUEST, 2, 0, OFFER, None)
    _check(tx.save_matching.call_args.args[1], 2)


def test_old_revision_and_decision_on_confirmed_results_deny() -> None:
    db, tx = _setup(SECOND)
    with pytest.raises(BusinessError) as stale:
        imports.submit(db, ACTOR, 5, REQUEST, 1, 0, OFFER, None)
    assert stale.value.code == Code.STALE
    choice = Decision(
        tx.matching.return_value.findings[0].id, "manual_note", "人工核对仍需补齐资料"
    )
    with pytest.raises(BusinessError) as denied:
        decisions.decide(db, ACTOR, 5, REQUEST, 2, 0, choice, None)
    assert denied.value.code == Code.MATCH
    tx.save_matching.assert_not_called()


@pytest.mark.parametrize("number", [0, 7])
def test_outside_workflow_cannot_trigger_a_change(number: int) -> None:
    with pytest.raises(BusinessError) as invalid:
        after_change(FIRST, number, FIRST, changed=True)
    assert invalid.value.code == Code.STAGE
