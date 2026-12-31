"""核验真实扫描、重扫和逐条人工处置，独立观察版本、任务、审计和放行。
所有反例仅作用于当前隔离栈，任何一步失败均不能拿后续返回值抵消。
"""

from apps.api.domain.review import Report, Reviews
from tests.m2.service import Group
from tests.m2.wire import Change, Form, Receipt, denied, read, request
from tests.m3.wire import route, wait
from tests.m5.observations import recorded
from tests.m6.jobs import stored
from tests.m7.storage import retry_audit
from tests.m7.wire import (
    EXPORTS,
    REASON,
    REVIEWS,
    SHORT,
    WAIVERS,
    Decision,
    Issue,
    Page,
    view,
)


def report(group: Group, page: Page) -> Report:
    """从同组织另一成员的事务读取已持久化扫描，核对问题和决定归属。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Reviews)
        result = tx.review(page.id)
        project = tx.project(page.id)
        assert result and result.status == page.status and result.project == page.id
        assert result.package == page.package and result.proof == page.proofId
        assert result.review == page.review and result.revision == page.inputRevision
        assert project.revision == page.revision and list(project.states) == page.states
        assert [(i.id, i.kind, i.risk, i.rule) for i in result.issues] == [
            (i.id, i.kind, i.risk, i.rule) for i in page.issues
        ]
        expected = {row.waiver.id: row.id for row in page.issues if row.waiver}
        assert {value.id: value.issue for value in result.waivers} == expected
        return result


def start(group: Group, project: Change) -> Page:
    """仅接受真实排版后的未启动或待核前态，先检查非法证明及跨组织拒绝。"""
    page = view(group.peer, project)
    assert page.status in {"empty", "stale"} and not page.review
    assert page.states[5] in {"not_started", "needs_review"}
    state = stored(group, project)
    assert state.proof and not state.proof.failures and state.proof.digest == page.proofId
    path = route(project, REVIEWS)
    denied(group.other.get(path, params={"revision": page.revision}), 403, "FORBIDDEN")
    form = request(page.revision, proofId=page.proofId)
    denied(group.other.post(path, json=form), 403, "FORBIDDEN")
    invalid = request(page.revision, proofId="0" * 64)
    denied(group.first.post(path, json=invalid), 409, "LAYOUT_CONFLICT")
    assert view(group.peer, project) == page
    return page


def scan(group: Group, before: Page) -> Page:
    """同输入版真实扫描，扫描快照、任务号及初始统计必须一致。"""
    path = route(before, REVIEWS)
    payload = request(before.revision, proofId=before.proofId)
    ticket = read(group.first.post(path, json=payload), Receipt, 202)
    assert ticket.id == before.id and ticket.revision == before.revision
    assert ticket.job != before.review
    wait(group.first, ticket, "review_scan")
    assert read(group.first.post(path, json=payload), Receipt, 202) == ticket
    recorded(group, payload)
    page = view(group.peer, ticket)
    assert page.status == "ready" and page.review == ticket.job and page.job is None
    assert page.states[5] == "in_progress" and not any(i.waiver for i in page.issues)
    current = report(group, page)
    assert current.job == ticket.job and not current.waivers and current.brief == page.brief
    layout = stored(group, page)
    assert layout.proof and layout.proof.digest == page.proofId == before.proofId
    counts = page.summary
    assert (
        f"待处理 {counts.open} 项，其中高风险 {counts.red} 项。已闭环 {counts.closed} 项。"
        in page.brief
    )
    return page


def form(item: Page, issue: Issue, reason: str = REASON) -> Form:
    """组装仅绑定当前扫描和问题的人工豁免请求，不复用请求号。"""
    return request(item.revision, review=item.review, issue=issue.id, reason=reason, confirmed=True)


def waive(group: Group, item: Page, issue: Issue, reason: str = REASON) -> Page:
    """核对原请求重放、永久决定与动态统计，只允许改变本条处置。"""
    path = route(item, WAIVERS)
    body = form(item, issue, reason)
    if reason != REASON:
        bad = {**body, "reason": "确认 接受 此风险"}
        denied(group.first.post(path, json=bad), 422, "INVALID_REQUEST")
        retry_audit(group, body, False)
        assert view(group.peer, item) == item
    result = read(group.first.post(path, json=body), Decision)
    assert (result.id, result.revision, result.review) == (item.id, item.revision, item.review)
    assert read(group.first.post(path, json=body), Decision) == result
    if reason != REASON:
        retry_audit(group, body, True)
    else:
        recorded(group, body)
    updated = view(group.peer, item)
    assert updated.review == item.review and updated.brief == item.brief
    changed = [i for i, j in zip(updated.issues, item.issues, strict=True) if i != j]
    [done] = changed
    assert done.id == issue.id and done.state == "waived"
    assert done.waiver and done.waiver.id == result.decision and done.waiver.reason == reason
    assert updated.summary.open == item.summary.open - 1
    assert updated.summary.red == item.summary.red - int(issue.risk == "red")
    decision = report(group, updated).waivers[-1]
    assert decision.id == result.decision and decision.reason == reason
    return updated


def _reject(group: Group, item: Page, issue: Issue) -> None:
    url = route(item, WAIVERS)
    denied(group.other.post(url, json=form(item, issue)), 403, "FORBIDDEN")
    for reason in ("", " " * 8, SHORT, "  " + SHORT + "   ", "确认 接受 此风险"):
        reply = group.first.post(url, json=form(item, issue, reason))
        denied(reply, 422, "INVALID_REQUEST")
    unconfirmed = {**form(item, issue), "confirmed": False}
    denied(group.first.post(url, json=unconfirmed), 422, "INVALID_REQUEST")
    for row in item.issues:
        if row.kind == "diff" and row.state == "closed":
            denied(group.first.post(url, json=form(item, row)), 409, "REVIEW_CONFLICT")
    assert view(group.peer, item) == item


def _deny_export(group: Group, item: Page) -> None:
    body = request(item.revision, review=item.review, formats=["docx", "pdf"], confirmed=True)
    denied(group.first.post(route(item, EXPORTS), json=body), 409, "REVIEW_CONFLICT")
    assert view(group.peer, item) == item


def rescan(group: Group, page: Page) -> Page:
    """在同版先处置一个红项再重扫。原请求保留追溯，旧扫描不能放行新问题。"""
    assert not page.canExport
    _deny_export(group, page)
    issue = next(row for row in page.issues if row.state == "open" and row.risk == "red")
    _reject(group, page, issue)
    previous = waive(group, page, issue, "已确认 接受 此风险")
    current = scan(group, previous)
    assert current.summary == page.summary and not current.canExport
    denied(group.first.post(route(page, WAIVERS), json=form(page, issue)), 409, "REVIEW_CONFLICT")
    old = request(page.revision, review=previous.review, formats=["pdf"], confirmed=True)
    denied(group.first.post(route(page, EXPORTS), json=old), 409, "REVIEW_CONFLICT")
    _deny_export(group, current)
    return current


def clear(group: Group, page: Page, *, optional: bool = False) -> Page:
    """逐条人工处理必办项。另以主动选择的普通黄项对照是否影响放行。"""
    assert page.status == "ready"
    for issue in page.issues:
        if issue.state == "open" and (issue.risk == "red" or issue.kind == "deferred"):
            assert not page.canExport
            reason = REASON if any(i.waiver for i in page.issues) else "已确认 接受 此风险"
            page = waive(group, page, issue, reason)
    assert page.canExport
    if optional:
        row = next(i for i in page.issues if i.risk == "amber" and i.state == "open")
        page = waive(group, page, row)
        assert page.canExport
    return page
