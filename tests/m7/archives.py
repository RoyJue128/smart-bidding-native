"""线下已投与中止沿用不同人工决定。复核历史对象、清洗任务及索引物理记录。
系统归档可撤下，原定稿摘要和授权下载仍须有效。
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from apps.api.clients.storage import SupabaseStorage
from apps.api.repositories.database import Unit
from tests.m1.scenarios import _create
from tests.m2.assets import remove
from tests.m2.service import Group
from tests.m2.wire import (
    HISTORY,
    Bid,
    Change,
    Form,
    Listing,
    Receipt,
    denied,
    hits,
    read,
    request,
    wait,
)
from tests.m3.wire import route
from tests.m5.observations import recorded
from tests.m6.jobs import payload
from tests.m7.decisions import report
from tests.m7.prepare import STOPPED
from tests.m7.storage import archived
from tests.m7.wire import ARCHIVES, Archive, Page, view

type Counts = tuple[int, int, int]


def inventory(group: Group) -> Counts:
    """独立统计本组织全部历史行、历史解析任务和文件行，含已停用记录。"""
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        org = unit.actor.org
        [row] = unit.conn.execute(
            """select (select count(*) from public.history_bids where org_id=%s),
                (select count(*) from public.async_jobs
                 where org_id=%s and job_type='history_parse'),
                (select count(*) from public.file_objects where org_id=%s)""",
            (org, org, org),
        ).fetchall()
        a, b, c = row
        assert type(a) is int and type(b) is int and type(c) is int
        return a, b, c


def status(group: Group, item: Change, expected: str) -> None:
    """复核项目状态和版本，核对当前组织历史行与解析任务直接关联。"""
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        project = unit.project(item.id)
        assert project.status == expected and project.revision == item.revision
        rows = unit.conn.execute(
            """select h.id,j.id from public.history_bids h left join public.async_jobs j on
            (h.org_id,h.id)=(j.org_id,j.history_id) and j.job_type='history_parse'
            where h.org_id=%s and h.project_id=%s""",
            (unit.actor.org, item.id),
        ).fetchall()
        if expected == "archived":
            assert isinstance(item, Archive) and rows == [(item.history, item.job)]
        else:
            assert not rows


def empty_project(group: Group) -> Change:
    """空项目完成真实初始化，未生成定稿时不允许按已投归档。"""
    ticket = _create(group.first, uuid4(), STOPPED)
    with group.db.begin(group.peer_uid) as unit:
        project = unit.project(ticket["id"])
    item = Change(id=project.id, revision=project.revision)
    assert project.status == "drafting"
    form = request(item.revision, mode="submitted", snapshot=1, confirmed=True)
    assert group.first.post(route(item, ARCHIVES), json=form).status_code == 409
    status(group, item, "drafting")
    return item


def abandon(group: Group, item: Change) -> None:
    """中止也要人工二次确认。无原件复制，无新增任务或历史行。"""
    url = route(item, ARCHIVES)
    form = request(item.revision, mode="abandoned", confirmed=True)
    before = inventory(group)
    denied(
        group.first.post(url, json={**form, **request(item.revision), "confirmed": False}),
        422,
        "INVALID_REQUEST",
    )
    denied(group.other.post(url, json=form), 403, "FORBIDDEN")
    receipt = read(group.first.post(url, json=form), Archive)
    assert read(group.first.post(url, json=form), Archive) == receipt
    assert receipt == Archive(
        id=item.id,
        revision=item.revision + 1,
        mode="abandoned",
        snapshot=None,
        history=None,
        job=None,
    )
    recorded(group, form)
    status(group, receipt, "abandoned")
    assert inventory(group) == before
    archived(group, receipt)


def submit(group: Group, page: Page) -> Archive:
    """并发重放同一请求，检查唯一回执和一次副本写入，拒绝未经二次确认的归档。"""
    assert page.status == "published" and page.snapshot
    path = route(page, ARCHIVES)
    body = request(page.revision, mode="submitted", snapshot=page.snapshot, confirmed=True)
    before = inventory(group)
    denied(
        group.first.post(path, json={**body, **request(page.revision), "confirmed": False}),
        422,
        "INVALID_REQUEST",
    )
    denied(group.other.post(path, json=body), 403, "FORBIDDEN")
    assert inventory(group) == before
    barrier = Barrier(2, timeout=30)

    def send(form: Form) -> Archive:
        barrier.wait()
        return read(group.first.post(path, json=form), Archive)

    storage: SupabaseStorage = group.app.state.storage
    with patch.object(storage, "put", wraps=storage.put) as writes, ThreadPoolExecutor(2) as pool:
        one, two = pool.map(send, [body, body])
        assert one == two == read(group.first.post(path, json=body), Archive)
        assert writes.call_count == 1
    assert one.revision == page.revision + 1 and one.id == page.id
    assert one.mode == "submitted" and one.snapshot == page.snapshot and one.history and one.job
    recorded(group, body)
    status(group, one, "archived")
    a, b, c = before
    assert inventory(group) == (a + 1, b + 1, c + 1)
    return one


def copied(group: Group, receipt: Archive) -> Bid:
    """按定稿清单核对实际副本与清洗后的检索结果，双选只取 PDF。"""
    archived(group, receipt)
    assert receipt.job and receipt.history
    wait(group.peer, Receipt(id=receipt.history, revision=1, job=receipt.job))
    page = view(group.peer, receipt)
    assert page.snapshot == receipt.snapshot and page.status == "published"
    kind = "pdf" if "pdf" in page.formats else "docx"
    [entry] = [f.artifact for f in report(group, page).files if f.format == kind]
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        item = tx.entry("history", receipt.history)
        assert item.project == page.id and item.source == "system_archive"
        _, key, _ = tx.file_object_for_entry(item)
    assert key != entry.key and payload(group, replace(entry, key=key)) == payload(group, entry)
    path = f"{HISTORY}/{receipt.history}"
    current = read(group.peer.get(path), Bid)
    assert current.source == "system_archive" and current.outcome == "submitted"
    listed = read(group.first.get(HISTORY), Listing[Bid])
    [row] = [bid for bid in listed.items if bid.id == current.id]
    assert row == current and row.submittedAt is None and item.submitted_at is None
    denied(group.other.get(path), 403, "FORBIDDEN")
    counts = group.counts(group.peer_uid, "history", current.id)
    if current.sanitized and current.status == "ready":
        assert current.blocks and counts == {current.revision: len(current.blocks)}
        rows = hits(group.peer, "巡检设备核对首段", "history")
        assert any(row.id == current.id and row.revision == current.revision for row in rows)
    else:
        assert not counts
    return current


def withdraw(group: Group, item: Bid, receipt: Archive) -> None:
    """撤下历史后，索引与原件授权撤回，原正式快照及两份下载不受影响。"""
    page = view(group.peer, receipt)
    remove(group, HISTORY, item)
    assert not group.counts(group.peer_uid, "history", item.id)
    assert all(hit.id != item.id for hit in hits(group.peer, "巡检设备核对首段", "history"))
    assert view(group.peer, receipt) == page
    for file in report(group, page).files:
        path = route(page, f"exports/{page.snapshot}")
        reply = group.peer.get(path, params={"format": file.format})
        assert reply.status_code == 200 and reply.content == payload(group, file.artifact)
