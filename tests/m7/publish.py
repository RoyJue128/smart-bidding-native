"""实栈正式导出与受控下载。拒绝未勾选、重复格式、跨组织和未发布快照。
发布后同时核对原件、二进制响应、清单、审计和真实事务，防止重放重复生成。
"""

from hashlib import sha256
from typing import Literal

from tests.m2.materials import DOCX, PDF
from tests.m2.service import Group
from tests.m2.wire import Change, Form, Receipt, denied, read, request
from tests.m3.wire import route, wait
from tests.m5.observations import recorded
from tests.m6.jobs import payload, stored
from tests.m7.decisions import report
from tests.m7.outputs import notices, verify
from tests.m7.prepare import Case
from tests.m7.probe import Pair, Probe
from tests.m7.storage import journal
from tests.m7.wire import EXPORTS, KINDS, Page, view

type Formats = tuple[Literal["docx", "pdf"], ...]


def enqueue(group: Group, item: Page, formats: Formats) -> tuple[Receipt, Form]:
    """只使用当前 ready 报告。先核对非法格式未触发任务，再正常入队。"""
    assert item.status == "ready" and item.canExport
    path = route(item, EXPORTS)
    body = request(item.revision, review=item.review, formats=list(formats), confirmed=True)
    denied(group.other.post(path, json=body), 403, "FORBIDDEN")
    for invalid in ([], ["pdf", "pdf"], ["txt"]):
        reply = group.first.post(path, json={**body, **request(item.revision), "formats": invalid})
        denied(reply, 422, "INVALID_REQUEST")
    denied(
        group.first.post(path, json={**body, **request(item.revision), "confirmed": False}),
        422,
        "INVALID_REQUEST",
    )
    assert view(group.peer, item) == item
    ticket = read(group.first.post(path, json=body), Receipt, 202)
    assert ticket.id == item.id and ticket.revision == item.revision and ticket.job != item.review
    return ticket, body


def pending(group: Group, item: Page, ticket: Receipt) -> Page:
    """入队、复验或失败时不允许下载半成品，不提前写终审决定。"""
    current = view(group.peer, item)
    assert current.status == "exporting" and current.job == ticket.job and current.snapshot is None
    assert current.states[5] == "in_progress" and current.review == item.review
    assert not report(group, current).files
    journal(group, current)
    for kind in KINDS:
        response = group.first.get(route(item, "exports/1"), params={"format": kind})
        denied(response, 409, "EXPORT_CONFLICT")
    return current


def download(group: Group, page: Page, pair: Pair) -> None:
    """正式响应逐字节对照两份复验候选，仅允许已发布格式。"""
    current = report(group, page)
    assert current.snapshot == page.snapshot and list(current.formats) == page.formats
    path = route(page, f"exports/{page.snapshot}")
    for kind in KINDS:
        params = {"format": kind}
        denied(group.other.get(path, params=params), 403, "FORBIDDEN")
        response = group.peer.get(path, params=params)
        if kind not in page.formats:
            denied(response, 409, "EXPORT_CONFLICT")
            continue
        assert response.status_code == 200 and "location" not in response.headers
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["content-disposition"].split(";")[0].lower() == "attachment"
        mime, header, expected = (
            (DOCX, b"PK\x03\x04", pair.files.docx)
            if kind == "docx"
            else (PDF, b"%PDF-", pair.files.pdf)
        )
        assert response.headers["content-type"].split(";")[0] == mime
        [file] = [f for f in page.files if f.format == kind]
        [artifact] = [f.artifact for f in current.files if f.format == kind]
        assert expected.startswith(header) and response.content == expected == payload(
            group, artifact
        )
        assert int(response.headers["content-length"]) == len(expected) == file.size
        assert file.digest == sha256(expected).hexdigest() == artifact.digest


def finish(group: Group, probe: Probe, ticket: Receipt, form: Form, prior: Page) -> Page:
    """确认终态任务与原请求的幂等性，重放不得触发转换、生成新快照或多记审计。"""
    wait(group.first, ticket, "final_export")
    result = view(group.peer, Change(id=ticket.id, revision=ticket.revision + 1))
    assert result.status == "published" and result.inputRevision == prior.revision
    assert result.formats == form["formats"] and result.review == prior.review
    assert result.issues == prior.issues and result.brief == prior.brief
    count = len(probe.pairs)
    path = route(ticket, EXPORTS)
    assert read(group.first.post(path, json=form), Receipt, 202) == ticket
    assert len(probe.pairs) == count and view(group.first, result) == result
    recorded(group, form)
    journal(group, result)
    return result


def physical(group: Group, probe: Probe, sample: Case, page: Page) -> int:
    """将最终双格式与冻结阶段四、阶段五及豁免快照逐项核对。"""
    pair = probe.pairs[-1]
    assert pair.notices == notices(page)
    assert sample.current.proof and page.proofId == sample.current.proof.proofId
    download(group, page, pair)
    result = probe.results[-1]
    assert result.actual_font == sample.current.font.actual and result.config
    assert result.config.margin_top == sample.current.config.marginTop
    assert result.config.line_height == sample.current.config.lineHeight
    assert result.config.font_label == sample.current.font.selected
    assert result.config.show_seal_box == sample.current.config.showSealBox
    return verify(sample.base, pair, result, result.config)


def single(group: Group, probe: Probe, sample: Case, ready: Page, formats: Formats) -> Page:
    """单选也要生成并实际复验两种格式，未选定的格式不允许发布。"""
    state = stored(group, ready)
    count = len(probe.results)
    ticket, body = enqueue(group, ready, formats)
    result = finish(group, probe, ticket, body, ready)
    assert len(probe.results) == count + 1 and state.docx
    assert probe.pairs[-1].source == state.docx.digest
    physical(group, probe, sample, result)
    return result
