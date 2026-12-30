# 审核放行及唯一快照的领域约束。合成文件只表示绑定关系。
# 实际文档转换与数据库并发由联调独立核验。
from dataclasses import replace
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Artifact, Extraction, Layout, LayoutConfig, Page, Segment
from apps.api.domain.records import Database, Job
from apps.api.domain.review import Issue, Publication, Report, Waiver
from apps.api.domain.verify_text import verify
from apps.api.domain.waivers import allowed, check, counts, formats, notices, order, release
from apps.api.domain.workflow import Actor
from apps.api.routers.reviews import Waive
from apps.api.services.library_lease import LeaseLost
from apps.api.services.review_tasks import Claim, persist

RED = Issue("i-1", "consistency", "AMOUNT", "金额不一致", "red", 4)
READY = Report(1, 14, "2", "a" * 64, "b" * 64, "ready", 6, (RED,), "本机提示", job=6)
DECISION = Waiver(1, "i-1", "已确认接受此风险", "内审一", "2026-12-30T00:00:00Z")
RESOLVED = replace(READY, waivers=(DECISION,))


def test_reason_boundary_and_current_review() -> None:
    assert not allowed(READY) and allowed(RESOLVED)
    check(READY, 6, "i-1", "已确认接受此风险", True)
    for reason in ("确认接受此风险", "确认 接受此 风险", "        ", "\u200b确认接受此风险"):
        with pytest.raises(BusinessError) as error:
            check(READY, 6, "i-1", reason, True)
        assert error.value.code == Code.BAD
    with pytest.raises(BusinessError):
        check(READY, 6, "i-1", DECISION.reason, False)
    for record in (RESOLVED, replace(READY, review=7), replace(READY, status="processing")):
        with pytest.raises(BusinessError):
            check(record, 6, "i-1", DECISION.reason, True)


def test_cannot_waive_diff_or_green() -> None:
    for item in (replace(RED, kind="diff"), replace(RED, risk="green")):
        with pytest.raises(BusinessError):
            check(replace(READY, issues=(item,)), 6, RED.id, DECISION.reason, True)


@pytest.mark.parametrize("values", [(), ("pdf", "pdf"), ("docx", "html"), ("PDF",)])
def test_invalid_format_selection(values: tuple[str, ...]) -> None:
    with pytest.raises(BusinessError) as error:
        formats(values)
    assert error.value.code == Code.BAD


def test_export_replay_cannot_republish_or_inherit_waiver() -> None:
    queued = order(RESOLVED, 6, ("pdf", "docx"))
    assert queued.formats == ("docx", "pdf") and queued.job is None
    with pytest.raises(BusinessError):
        order(queued, 6, queued.formats)
    with pytest.raises(BusinessError):
        order(READY, 6, ("pdf",))
    with pytest.raises(BusinessError):
        order(RESOLVED, 7, ("pdf",))
    docx = Publication("docx", Artifact("orgs/1/" + "1" * 32, "d" * 64, 20))
    pdf = Publication("pdf", Artifact("orgs/1/" + "2" * 32, "e" * 64, 30))
    running = replace(queued, job=10)
    for invalid in ((pdf,), (docx, docx), (docx, replace(pdf, artifact=docx.artifact))):
        with pytest.raises(BusinessError):
            release(running, invalid)
    finished = release(running, (docx, pdf))
    assert finished.status == "published"
    with pytest.raises(BusinessError):
        release(finished, (docx, pdf))


def test_risk_page_uses_current_review_only() -> None:
    assert not notices(READY)
    (notice,) = notices(RESOLVED)
    assert (notice.issue, notice.title, notice.reason, notice.alias, notice.at) == (
        RED.id,
        RED.title,
        DECISION.reason,
        DECISION.alias,
        DECISION.at,
    )
    assert counts(READY)[2].red == counts(READY)[2].open == 1
    assert counts(RESOLVED)[2].closed == 1 and counts(RESOLVED)[2].red == 0
    assert RESOLVED.brief == READY.brief
    with pytest.raises(BusinessError):
        notices(replace(RESOLVED, waivers=(DECISION, replace(DECISION, id=2))))


def test_final_separate_from_draft_and_rechecks_content() -> None:
    parts = (Segment("a", "heading", 0, 0, "报价"), Segment("a", "cell", 1, 1, "462.00"))
    selected = LayoutConfig()
    doc = Artifact("d", "a" * 64, 123)
    pdf = Artifact("p", "b" * 64, 321)
    state = Layout(1, 14, "2", "c" * 64, selected, "confirmed", 6, doc, pdf)
    flags = (
        "a4",
        "styles",
        "seal",
        "toc",
        "templates",
        "pagination",
        "attachments",
        "glyphs",
        "amounts",
        "pdfText",
        "noDraft",
        "riskPage",
    )
    actual = Extraction(
        parts, (Page(1, "cover"), Page(2, "body", "a")), flags, "核验字体", selected
    )
    assert verify(state, parts, (), actual, (), final=True).status == "ready"
    assert verify(state, parts, (), actual, ()).status == "blocked"
    for incomplete in (flags[:-1], (*flags[:-2], "riskPage"), (*flags, "watermark")):
        with pytest.raises(BusinessError) as error:
            verify(state, parts, (), replace(actual, checks=incomplete), (), final=True)
        assert error.value.code == Code.EXPORT
    altered = replace(actual, segments=(parts[0], replace(parts[1], text="463.00")))
    assert verify(state, parts, (), altered, (), final=True).status == "blocked"
    assert verify(state, parts, (), actual, ("宋体",), final=True).status == "blocked"


@pytest.mark.parametrize("space", [" ", "　", "  "])
def test_internal_whitespace_counted_only_for_reason_length(space: str) -> None:
    reason = space.join(("确认", "接受", "此风险"))
    payload = {
        "requestId": UUID(int=1),
        "revision": 14,
        "review": 6,
        "issue": "i-1",
        "confirmed": True,
        "reason": reason,
    }
    short = Waive.model_validate(payload)
    with pytest.raises(BusinessError) as invalid:
        check(READY, short.review, short.issue, short.reason, short.confirmed)
    assert invalid.value.code == Code.BAD
    accepted = Waive.model_validate({**payload, "reason": "　已" + reason + "  "})
    check(READY, accepted.review, accepted.issue, accepted.reason, accepted.confirmed)
    assert accepted.reason == "已" + reason
    decision = replace(DECISION, reason=accepted.reason)
    assert notices(replace(READY, waivers=(decision,)))[0].reason == "已" + reason


@pytest.mark.parametrize(
    ("revision", "expired", "status", "current"),
    [
        (4, False, "running", True),
        (2, True, "running", True),
        (2, False, "cancelled", True),
        (2, False, "running", False),
    ],
)
def test_old_or_expired_claim_never_publishes(
    revision: int, expired: bool, status: str, current: bool
) -> None:
    actor = Actor(UUID(int=1), 1, "本机")
    db = MagicMock(spec=Database)
    unit = db.begin.return_value.__enter__.return_value
    unit.actor = actor
    unit.job.return_value = Job(
        10, 1, revision, "final_export", status, 10, "核对", expired, current
    )
    state = replace(order(RESOLVED, 6, ("docx",)), job=10)
    claim = Claim(10, 2, actor, state)
    file = Publication("docx", Artifact("orgs/1/" + "4" * 32, "d" * 64, 20))
    with pytest.raises(LeaseLost):
        persist(db, claim, release(state, (file,)))
    unit.job.assert_called_once_with(10, True)
    unit.save_review.assert_not_called()
    unit.transition.assert_not_called()
