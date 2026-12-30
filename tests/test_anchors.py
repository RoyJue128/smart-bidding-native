"""用固定 UTC 时点和合成记录验证原文预览的会话、版本与访问边界。
只调用领域规则，HTTP 会话解析和文档渲染由集成测试覆盖。
"""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from apps.api.domain.anchors import (
    Anchor,
    BoundingBox,
    Failure,
    MemberSession,
    PreviewError,
    Project,
    authorize,
    check_request,
    require_member,
)

EXPIRES_AT = datetime(2030, 1, 1, tzinfo=UTC)
BEFORE_EXPIRY = EXPIRES_AT - datetime.resolution
MEMBER = MemberSession(org_id="org-a", alias="M0-A", expires_at=EXPIRES_AT)
PROJECT = Project("org-a", "project-01", revision=1, stage=1, confirmed_through=0)
ANCHOR = Anchor(PROJECT, "anchor-01", 1, 1, BoundingBox(0.08, 0.20, 0.92, 0.26))

# 固定采用 OpenAPI 0.1.0 的上限，避免领域常量变动同时改变测试预期。
LAST_REVISION = 2_147_483_647


def test_member_is_valid_one_microsecond_before_expiry() -> None:
    assert require_member(MEMBER, BEFORE_EXPIRY) == MEMBER


@pytest.mark.parametrize(
    "now",
    [
        pytest.param(EXPIRES_AT, id="at-expiry"),
        pytest.param(EXPIRES_AT + datetime.resolution, id="after-expiry"),
    ],
)
def test_expiry_is_exclusive(now: datetime) -> None:
    with pytest.raises(PreviewError) as caught:
        require_member(MEMBER, now)
    assert caught.value.code == Failure.UNAUTHENTICATED


@pytest.mark.parametrize(
    "member",
    [
        pytest.param(None, id="missing"),
        pytest.param(replace(MEMBER, active=False), id="revoked"),
        pytest.param(replace(MEMBER, expires_at=EXPIRES_AT.replace(tzinfo=None)), id="no-timezone"),
        pytest.param(replace(MEMBER, org_id=""), id="no-organization"),
        pytest.param(replace(MEMBER, alias=""), id="no-watermark-alias"),
    ],
)
def test_invalid_session_cannot_preview_even_before_expiry(member: MemberSession | None) -> None:
    with pytest.raises(PreviewError) as caught:
        require_member(member, BEFORE_EXPIRY)
    assert caught.value.code == Failure.UNAUTHENTICATED


@pytest.mark.parametrize("tool", [None, "preview"], ids=["page", "tool"])
@pytest.mark.parametrize("revision", [1, LAST_REVISION])
def test_matching_version_at_both_contract_limits(tool: str | None, revision: int) -> None:
    project = replace(PROJECT, revision=revision)
    anchor = replace(ANCHOR, project=project, revision=revision)
    check_request(PROJECT.project_id, ANCHOR.anchor_id, revision, tool)
    assert authorize(MEMBER, PROJECT.project_id, ANCHOR.anchor_id, revision, anchor) == anchor


@pytest.mark.parametrize("revision", [-1, 0, LAST_REVISION + 1, True])
def test_reject_invalid_version_before_lookup(revision: int) -> None:
    with pytest.raises(PreviewError) as caught:
        check_request(PROJECT.project_id, ANCHOR.anchor_id, revision, "preview")
    assert caught.value.code == Failure.INVALID_REQUEST


def test_tool_cannot_claim_another_operation() -> None:
    with pytest.raises(PreviewError) as caught:
        check_request(PROJECT.project_id, ANCHOR.anchor_id, 1, "export")
    assert caught.value.code == Failure.FORBIDDEN


@pytest.mark.parametrize(
    ("request_version", "project_version", "anchor_version"),
    [(1, 2, 2), (2, 1, 1), (1, 2, 1), (2, 2, 1)],
    ids=["old-request", "future-request", "project-changed", "stale-anchor"],
)
def test_versions_must_refer_to_the_same_document(
    request_version: int, project_version: int, anchor_version: int
) -> None:
    project = replace(PROJECT, revision=project_version)
    anchor = replace(ANCHOR, project=project, revision=anchor_version)
    with pytest.raises(PreviewError) as caught:
        authorize(MEMBER, PROJECT.project_id, ANCHOR.anchor_id, request_version, anchor)
    assert caught.value.code == Failure.STALE_VERSION


@pytest.mark.parametrize(
    "record",
    [
        pytest.param(None, id="missing-anchor"),
        pytest.param(replace(ANCHOR, project=replace(PROJECT, org_id="org-b")), id="other-org"),
        pytest.param(
            replace(ANCHOR, project=replace(PROJECT, project_id="project-02")), id="other-project"
        ),
        pytest.param(replace(ANCHOR, anchor_id="anchor-02"), id="other-anchor"),
    ],
)
def test_lookup_must_match_the_members_scope(record: Anchor | None) -> None:
    with pytest.raises(PreviewError) as caught:
        authorize(MEMBER, PROJECT.project_id, ANCHOR.anchor_id, 1, record)
    assert caught.value.code == Failure.FORBIDDEN


@pytest.mark.parametrize(("stage", "confirmed"), [(1, 0), (2, 1), (6, 5), (6, 6)])
def test_can_read_current_or_confirmed_stage(stage: int, confirmed: int) -> None:
    project = replace(PROJECT, stage=stage, confirmed_through=confirmed)
    anchor = replace(ANCHOR, project=project)
    assert authorize(MEMBER, PROJECT.project_id, ANCHOR.anchor_id, 1, anchor) == anchor


@pytest.mark.parametrize(
    ("stage", "confirmed"),
    [(0, 0), (7, 6), (3, 1), (3, 4)],
    ids=["before-first", "past-final", "predecessor-pending", "future-confirmation"],
)
def test_reject_invalid_stage_or_confirmation(stage: int, confirmed: int) -> None:
    project = replace(PROJECT, stage=stage, confirmed_through=confirmed)
    with pytest.raises(PreviewError) as caught:
        authorize(MEMBER, PROJECT.project_id, ANCHOR.anchor_id, 1, replace(ANCHOR, project=project))
    assert caught.value.code == Failure.STAGE_CONFLICT
