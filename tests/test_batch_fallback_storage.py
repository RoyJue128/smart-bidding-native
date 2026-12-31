# 用合成快照独立重放仓储读写边界，缺字段须兼容，不能从任务历史推断。
# 不启动数据库或模型。仅核对发布、版本、授权和已有 JSONB 的字段语义。
import json
from dataclasses import asdict, replace
from hashlib import sha256
from uuid import UUID, uuid4

import pytest

from apps.api.domain.authoring import Book, Node, Section
from apps.api.domain.errors import BusinessError
from apps.api.domain.matches import Decision, Finding, Matching
from apps.api.domain.records import Job
from apps.api.domain.review import Issue, Report
from apps.api.domain.tenders import Clause, Delta, Document, Line, Package, Tender
from apps.api.domain.workflow import Actor, Stage
from apps.api.repositories import decisions, pricing, section_rows, tender_rows
from apps.api.repositories.database import Unit
from apps.api.repositories.reviews import _scan_result
from apps.api.repositories.section_changes import validate_book, validate_publish, validate_task
from apps.api.repositories.tenders import _validate

BASIS = "a" * 64
BOOK = Book(
    1,
    3,
    "p",
    BASIS,
    (Node("a", "", "甲"), Node("b", "", "乙")),
    (Section("a", 1, "合成一"), Section("b", 1, "合成二")),
    task="chapter_draft",
    target="a",
    job=7,
)
REPORT = Report(1, 3, "p", "b" * 64, BASIS, review=7, job=7)
ISSUE = Issue("i", "consistency", "rule", "合成", "amber", 4)
MATCH = Matching(1, 3, 1, "p", "processing", BASIS, job=7)
FINDING = Finding("i", "", "metadata", "MANUAL", "amber", "合成")
LINE = Line("1", "合成", "甲", "1", 1, (0.1, 0.1, 0.8, 0.2), "p")
ROW = Clause("d1-1", 1, LINE, "metadata", "sec-01", None, "amber", False, False, "rule", "合成")
DOC = Document(1, 1, 1, "primary_tender", "application/pdf", BASIS, 1)
TENDER = Tender(1, 3, "ready", (DOC,), 7, (Package("p", "包"),), "p", (ROW,))
STATES = (Stage.CONFIRMED, Stage.ACTIVE, *((Stage.LOCKED,) * 4))


class _Claims(Unit):
    """只替换数据库行读取，调用真实仓储的发布校验。"""

    def __init__(self, kind: str) -> None:
        self.actor = Actor(UUID(int=1), 1, "合成")
        self.owner = self.actor
        self.claim = Job(7, 1, 2, kind, "running", 10, "", False, True)

    def job(self, identifier: int, lock: bool = False) -> Job:
        assert identifier == self.claim.id and (lock or self.claim.status == "succeeded")
        return self.claim

    def job_owner(self, identifier: int) -> Actor:
        assert identifier == self.claim.id
        return self.owner

    def _previous_match(self, project: int) -> Matching:
        assert project == MATCH.project
        return MATCH


def test_old_snapshots_default_to_false_and_new_results_round_trip() -> None:
    book = replace(
        BOOK, fallback=True, sections=(replace(BOOK.sections[0], fallback=True), BOOK.sections[1])
    )
    match = replace(
        MATCH, status="ready", findings=(replace(FINDING, advice="建议", fallback=True),)
    )
    report = replace(REPORT, status="ready", brief="合成", fallback=True)
    original = replace(ROW, fallback=True)
    after = replace(ROW, id="d2-1", document=2, fallback=True)
    tender = replace(TENDER, changes=(Delta("replace", original, after),))
    assert section_rows._BOOK.validate_python(asdict(book)) == book
    assert pricing._STATE.validate_python(asdict(match)) == match
    assert decisions._REPORT.validate_python(asdict(report)) == report
    assert tender_rows._STATE.validate_python(asdict(tender)) == tender
    assert tender_rows._CLAUSES.validate_python([asdict(original)]) == (original,)

    def legacy(fields: list[tuple[str, object]]) -> dict[str, object]:
        return {k: v for k, v in fields if k != "fallback"}

    assert section_rows._BOOK.validate_python(asdict(book, dict_factory=legacy)) == BOOK
    old = pricing._STATE.validate_python(asdict(match, dict_factory=legacy))
    assert old.findings == (replace(FINDING, advice="建议"),)
    assert decisions._REPORT.validate_python(asdict(report, dict_factory=legacy)) == replace(
        report, fallback=False
    )
    previous = tender_rows._STATE.validate_python(asdict(tender, dict_factory=legacy))
    assert previous.changes == (Delta("replace", ROW, replace(after, fallback=False)),)
    assert tender_rows._CLAUSES.validate_python([asdict(original, dict_factory=legacy)]) == (ROW,)


def test_clause_fingerprint_reuses_unmarked_rows_only() -> None:
    old = asdict(ROW)
    old.pop("fallback", None)
    raw = json.dumps(old, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    expected = sha256(raw).hexdigest()
    assert tender_rows._member(ROW)["hash"] == expected
    tagged = tender_rows._member(replace(ROW, fallback=True))
    assert tagged["hash"] != expected
    assert tender_rows._CLAUSES.validate_python([tagged["item"]])[0].fallback


def test_manual_clause_changes_keep_provenance_and_risk() -> None:
    row = replace(ROW, fallback=True)
    initial = replace(TENDER, clauses=(row,))
    edited = replace(row, text="人工核对", confirmed=True)
    newer = replace(initial, clauses=(edited,), revision=4)
    _validate(newer, initial)
    _validate(replace(initial, revision=5, clauses=(replace(edited, confirmed=False),)), newer)
    for altered in (
        replace(edited, fallback=False),
        replace(edited, source="ai"),
        replace(edited, line=replace(LINE, chapter="乙")),
        replace(edited, confidence="99"),
        replace(edited, risk="green"),
        replace(edited, critical=True),
        replace(edited, star=True),
    ):
        with pytest.raises(BusinessError):
            _validate(replace(newer, clauses=(altered,)), initial)
    with pytest.raises(BusinessError):
        _validate(newer, TENDER)


def test_addendum_preserves_source_on_each_side() -> None:
    doc = replace(DOC, id=2, file_id=2, kind="addendum")
    item = replace(ROW, id="d2-1", document=2, fallback=True, star=True, critical=True, risk="red")
    old = replace(TENDER, status="updating", documents=(DOC, doc))
    delta = Delta("uncertain", None, item)
    pending = replace(old, status="review_delta", changes=(delta,))
    _validate(pending, old)
    change = Delta("replace", ROW, item)
    applied = replace(pending, revision=4, status="ready", clauses=(item,), changes=(change,))
    _validate(applied, pending)
    for bad in (
        replace(change, before=replace(ROW, fallback=True)),
        replace(change, after=replace(item, fallback=False)),
    ):
        with pytest.raises(BusinessError):
            _validate(replace(applied, changes=(bad,)), pending)


def test_draft_updates_only_target_for_current_claim() -> None:
    before = replace(BOOK, fallback=True)
    first, other = before.sections
    draft = replace(first, draft="建议", hints=("复核",), fallback=True)
    after = replace(before, task="", target="", sections=(draft, other))
    validate_publish(before, after)
    validate_publish(
        replace(before, sections=after.sections),
        replace(after, sections=(replace(draft, fallback=False), other)),
    )
    for wrong in (
        replace(after, fallback=False),
        replace(after, revision=4),
        replace(after, job=8),
        replace(after, sections=(draft, replace(other, fallback=True))),
        replace(after, sections=(replace(draft, confirmed=True), other)),
        replace(after, sections=(replace(draft, human="覆盖", version=2), other)),
        replace(after, sections=(replace(draft, version=2), other)),
        replace(after, nodes=(replace(before.nodes[0], title="改变"), before.nodes[1])),
    ):
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            validate_publish(before, wrong)


def test_publish_rejects_wrong_project_even_with_same_input_and_job() -> None:
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        validate_publish(BOOK, replace(BOOK, project=2, task="", target=""))


def test_plan_can_mark_itself_but_not_sections() -> None:
    plan = replace(BOOK, task="outline_plan", target="")
    after = replace(plan, task="", fallback=True)
    validate_publish(plan, after)
    wrong = replace(after, sections=tuple(replace(s, fallback=True) for s in after.sections))
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        validate_publish(plan, wrong)
    altered = replace(BOOK, revision=4, job=None, fallback=False)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        validate_task(altered, after)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        validate_book(replace(after, revision=4, job=None, fallback=False), after)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        validate_book(replace(wrong, revision=4, job=None), after)


def test_scan_can_tag_only_its_own_result_and_export_cannot_change_it() -> None:
    result = replace(REPORT, status="ready", issues=(ISSUE,), brief="合成", fallback=True)
    _scan_result(REPORT, result)
    for wrong in (
        replace(result, revision=4),
        replace(result, job=8),
        replace(result, proof="c" * 64),
        replace(result, basis="d" * 64),
        replace(result, review=6),
        replace(result, formats=("pdf",)),
        replace(result, snapshot=5),
        replace(result, package="q"),
    ):
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            _scan_result(REPORT, wrong)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        _scan_result(result, replace(result, fallback=False))
    store = _Claims("review_scan")
    store.claim = replace(store.claim, status="succeeded")
    exported = replace(result, status="exporting", formats=("pdf",), job=None, fallback=False)
    with pytest.raises(BusinessError, match="STALE_VERSION"):
        store._begin_export(exported, result, uuid4())


def test_match_publish_rejects_input_or_decision_changes() -> None:
    store = _Claims("match_recalculate")
    result = replace(MATCH, status="ready", findings=(FINDING,))
    store._match_publish(result, STATES, STATES)
    for wrong in (
        replace(result, revision=4),
        replace(result, rule_version=2),
        replace(result, package="q"),
        replace(result, basis="d" * 64),
        replace(result, decisions=(Decision("i", "deferred", "人工处置"),)),
    ):
        with pytest.raises(BusinessError, match="STALE_VERSION"):
            store._match_publish(wrong, STATES, STATES)


@pytest.mark.parametrize("fault", ["expired", "stale", "foreign"])
def test_fallback_does_not_bypass_ownership_or_lease(fault: str) -> None:
    store = _Claims("chapter_draft")
    if fault == "foreign":
        store.owner = Actor(UUID(int=2), 2, "合成")
    else:
        store.claim = replace(store.claim, expired=fault == "expired", current=fault != "stale")
    tagged = replace(BOOK.sections[0], draft="建议", fallback=True)
    draft = replace(BOOK, sections=(tagged, BOOK.sections[1]), task="", target="")
    with pytest.raises(BusinessError, match="JOB_CONFLICT|STALE_VERSION"):
        store._publish_book(draft, BOOK, None)
    store.claim = replace(store.claim, kind="review_scan")
    with pytest.raises(BusinessError, match="JOB_CONFLICT|STALE_VERSION"):
        store._claim_review(replace(REPORT, status="ready", fallback=True), "review_scan")
    store.claim = replace(store.claim, kind="match_recalculate")
    item = replace(FINDING, advice="建议", fallback=True)
    with pytest.raises(BusinessError, match="JOB_CONFLICT"):
        store._match_publish(replace(MATCH, status="ready", findings=(item,)), STATES, STATES)
