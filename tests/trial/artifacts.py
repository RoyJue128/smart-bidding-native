"""只用当前成员公开接口发布、人工归档和重读。双格式在内存核实后只保留摘要。
不写入项目目录或浏览器下载目录。归档时间不得代填实际投标日。
"""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import httpx

from apps.api.domain.review import RISK_TITLE
from tests.m2.materials import DOCX, PDF
from tests.m2.wire import HISTORY, Bid, Change, Listing, Receipt, preview, read, request, wait
from tests.m3.materials import OPEN
from tests.m3.wire import route
from tests.m5.materials import UPPER
from tests.m6.baseline import STAMP
from tests.m6.damage import WORD, document
from tests.m6.paper import BID
from tests.m7.decisions import form
from tests.m7.outputs import _headers, _risk, notices
from tests.m7.wire import (
    ARCHIVES,
    EXPORTS,
    KINDS,
    WAIVERS,
    Archive,
    Decision,
    Page,
    view,
)
from tests.trial.journey import BODY, _queued


@dataclass(frozen=True, repr=False)
class Snapshot:
    receipt: Archive
    page: Page
    item: Bid


def _word(data: bytes, page: Page) -> None:
    with ZipFile(BytesIO(data)) as source:
        assert source.testzip() is None
        _headers(source)
    nodes = list(document(data).iter(WORD + "p"))
    rows = [
        ("".join(n.text or "" for n in p.iter(WORD + "t")), p.attrib[BID + "role"]) for p in nodes
    ]
    _risk([s for s, role in rows if role == "risk"], notices(page))
    assert BODY in [s for s, role in rows if role == "paragraph"]
    assert any(UPPER in s for s, _ in rows)
    assert any(role == "attachment" for _, role in rows)


def _pdf(data: bytes, page: Page) -> None:
    with OPEN(stream=data, filetype="pdf") as doc:
        assert doc.get_toc() and len(doc) > 3
        pages = ["".join(p.get_text().split()) for p in doc]
        assert all(STAMP not in text for text in pages)
        assert RISK_TITLE in pages[0]
        for note in notices(page):
            assert "".join(note.reason.split()) in "".join(pages)
        assert BODY in "".join(pages) and UPPER in "".join(pages)


def download(client: httpx.Client, page: Page) -> None:
    """按定稿快照读取两个文件，检查授权下载头、长度、哈希、正文、金额和风险首页。"""
    assert page.status == "published" and page.snapshot and page.formats == list(KINDS)
    path = route(page, f"exports/{page.snapshot}")
    for item in page.files:
        response = client.get(path, params={"format": item.format})
        assert response.status_code == 200 and "location" not in response.headers
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["content-disposition"].startswith("attachment")
        data = response.content
        assert int(response.headers["content-length"]) == item.size == len(data)
        assert sha256(data).hexdigest() == item.digest
        mime, check = (DOCX, _word) if item.format == "docx" else (PDF, _pdf)
        assert response.headers["content-type"].split(";")[0] == mime
        check(data, page)
        print(item.format, item.size, item.digest, flush=True)


def _submitted(client: httpx.Client, receipt: Archive) -> Snapshot:
    assert receipt.history and receipt.mode == "submitted"
    item = read(client.get(f"{HISTORY}/{receipt.history}"), Bid)
    assert item.source == "system_archive" and item.outcome == "submitted"
    assert item.submittedAt is None and item.status == "ready" and item.sanitized and item.blocks
    rows = read(client.get(HISTORY), Listing[Bid])
    assert [r for r in rows.items if r.source == "system_archive"] == [item]
    assert preview(client, HISTORY, item, 1)
    page = view(client, receipt)
    assert page.snapshot == receipt.snapshot and page.revision == page.inputRevision + 2
    download(client, page)
    return Snapshot(receipt, page, item)


def publish(client: httpx.Client, page: Page) -> Page:
    """在合成样本上逐条二次确认，再显式选择双格式。正式发布本身不创建历史条目。"""
    for issue in page.issues:
        if issue.state == "open" and (issue.risk == "red" or issue.kind == "deferred"):
            assert not page.canExport
            body = form(page, issue)
            decision = read(client.post(route(page, WAIVERS), json=body), Decision)
            assert decision.review == page.review
            page = view(client, decision)
    assert page.canExport and notices(page)
    ticket = _queued(
        client,
        page,
        EXPORTS,
        "final_export",
        review=page.review,
        formats=list(KINDS),
        confirmed=True,
    )
    final = view(client, Change(id=ticket.id, revision=ticket.revision + 1))
    assert final.proofId == page.proofId and final.review == page.review
    assert not any(
        b.source == "system_archive" for b in read(client.get(HISTORY), Listing[Bid]).items
    )
    download(client, final)
    return final


def archive(client: httpx.Client, final: Page, submitted: UUID | None = None) -> Snapshot:
    """单独选择已投并确认归档。幂等回执须指向同一版本和唯一历史解析任务。"""
    body = request(final.revision, mode="submitted", snapshot=final.snapshot, confirmed=True)
    if submitted is not None:
        body["requestId"] = str(submitted)
    path = route(final, ARCHIVES)
    receipt = read(client.post(path, json=body), Archive)
    assert receipt == read(client.post(path, json=body), Archive)
    assert receipt.snapshot == final.snapshot and receipt.history and receipt.job
    wait(client, Receipt(id=receipt.history, revision=1, job=receipt.job))
    return _submitted(client, receipt)


def restored(client: httpx.Client, before: Snapshot) -> None:
    """重启并重新登录，按原版次读取历史原件水印页和正式成品。"""
    assert _submitted(client, before.receipt) == before
