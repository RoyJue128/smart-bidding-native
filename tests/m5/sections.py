"""核对独立草稿、人工版本、并发冲突、回滚、逐章确认和下游重验。
已知正文在内存逐字比较，出错只报告用例位置。
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx

from tests.m2.materials import LEGACY
from tests.m2.service import Group
from tests.m2.wire import HISTORY, Form, Receipt, check_footer, denied, preview, read, request
from tests.m3.projects import locked
from tests.m3.wire import route, tables, wait
from tests.m5.materials import FIRST, SECOND
from tests.m5.observations import bindings, history, lease, published, recorded, stored
from tests.m5.observer import TIMEOUT, Monitor
from tests.m5.outline import TARGET
from tests.m5.prepare import Start
from tests.m5.wire import CONFLICT, STALE, Book, Chapter, Saved, book, confirm, outline, versions

DRAFT = "chapter_draft"
PLACEHOLDER = "【待补充：验收证明】"


def _endpoint(page: Book, key: str, part: str = "") -> str:
    return route(page, f"sections/{key}" + ("/" + part if part else ""))


def change(group: Group, page: Book, key: str, part: str = "", **data: object) -> Book:
    """对指定章发起人工操作，再用另一会话复读。确认只改状态，其余写入须新增版本。"""
    old = page.one(key)
    body = request(page.revision, version=old.version, **data)
    path = _endpoint(page, key, part)
    call = group.first.post if part else group.first.put
    ack = read(call(path, json=body), Saved)
    assert (ack.id, ack.revision) == (page.id, page.revision + 1)
    recorded(group, body, "保存正文" if data.get("action") == "save" else None)
    after = book(group.peer, ack)
    current = after.one(key)
    assert ack.version == current.version == old.version + int(part != "confirmations")
    assert current.confirmed == (part == "confirmations")
    assert stored(group, after).sections
    return after


def _denied(group: Group, page: Book, key: str, form: Form, part: str = "") -> None:
    method = group.first.post if part else group.first.put
    reply = method(_endpoint(page, key, part), json=form)
    assert reply.status_code in {409, 422}
    assert book(group.peer, page) == page


def enqueue(group: Group, page: Book, key: str) -> Receipt:
    """使用已保存的项目和章节双版本发起真实草稿任务。"""
    body = request(page.revision, version=page.one(key).version)
    receipt = read(group.first.post(_endpoint(page, key, "drafts"), json=body), Receipt, 202)
    assert (receipt.id, receipt.revision) == (page.id, page.revision + 1)
    return receipt


def draft(group: Group, monitor: Monitor, page: Book, key: str) -> Book:
    """记录重生成时旧稿与正文的可见性，核实只有指定章节的建议发生变化。"""
    with monitor.pause(DRAFT):
        receipt = enqueue(group, page, key)
        assert monitor.started.wait(TIMEOUT)
        current = book(group.peer, receipt)
        assert (current.status, current.job) == ("processing", receipt.job)
        assert current.sections == page.sections
        directory = outline(group.first, receipt)
        assert directory.status == "confirmed" and directory.job is None
        pending = lease(group, receipt, DRAFT)
        assert pending.target == key
    assert monitor.finished.wait(TIMEOUT)
    wait(group.first, receipt, DRAFT)
    published(group, receipt, pending)
    result = book(group.first, receipt)
    old, section = page.one(key), result.one(key)
    assert (section.human, section.version, section.confirmed) == (
        old.human,
        old.version,
        old.confirmed,
    )
    assert len(section.draft.splitlines()) >= 2 and len(section.history) <= 3
    assert not any(x in section.draft for x in (*LEGACY, "承诺", "三个月", "3个月", "462.00"))
    assert all(result.one(row.id) == row for row in page.sections if row.id != key)
    return result


def _compare(group: Group, page: Book, key: str) -> Book:
    start = Barrier(2)
    path = _endpoint(page, key)
    candidates = (SECOND, "同时修改的另一个版本")

    def submit(client: httpx.Client, text: str) -> httpx.Response:
        form = request(
            page.revision, version=page.one(key).version, action="save", text=text, confirmed=True
        )
        start.wait(timeout=TIMEOUT)
        return client.put(path, json=form)

    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [
            pool.submit(submit, client, text)
            for client, text in zip((group.first, group.peer), candidates, strict=True)
        ]
        replies = [task.result(timeout=TIMEOUT) for task in tasks]
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    winner = next(i for i, r in enumerate(replies) if r.status_code == 200)
    denied(replies[1 - winner], 409, STALE)
    saved = read(replies[winner], Saved)
    assert saved.revision == page.revision + 1 and saved.version == page.one(key).version + 1
    result = book(group.peer, saved)
    assert result.one(key).human == candidates[winner]
    stale = request(
        result.revision,
        version=page.one(key).version,
        action="save",
        text=candidates[1 - winner],
        confirmed=True,
    )
    denied(group.first.put(path, json=stale), 409, STALE)
    assert book(group.first, saved) == result
    return result


def _history_links(group: Group, start: Start, section: Chapter) -> None:
    for entry in section.history:
        assert (entry.kind, entry.id, entry.revision) == (
            "history",
            start.history.id,
            start.history.revision,
        )
        assert entry.page in {block.page for block in start.history.blocks}
        image = preview(group.first, HISTORY, start.history, entry.page)
        check_footer(image, "内部管理员", entry.page)


def edit(group: Group, monitor: Monitor, page: Book, start: Start) -> tuple[Book, str]:
    """保存、二次起草、逐段采纳、并发手改和恢复均对照同一章的完整历史。"""
    key = next(c.id for c in page.sections if c.title == TARGET)
    original = page.one(key)
    assert not original.human and not original.draft and original.version == 0
    assert not versions(group.peer, page, key)
    initial = change(group, page, key, action="save", text=FIRST)
    proposed = draft(group, monitor, initial, key)
    refreshed = draft(group, monitor, proposed, key)
    history(group, refreshed, key, [FIRST])
    assert "conflict" in monitor.issues
    for outcome in (proposed, refreshed):
        checked = outcome.one(key)
        assert any("冲突" in h and "待核" in h for h in checked.hints)
        assert "试运行期限" in checked.draft and "人工核对" in checked.draft
        assert checked.human == FIRST and checked.version == 1
    _history_links(group, start, refreshed.one(key))
    bindings(group, refreshed)
    bad = request(refreshed.revision, version=1, action="replace", paragraph=1, confirmed=False)
    _denied(group, refreshed, key, bad)
    accepted = change(group, refreshed, key, action="append", paragraph=1)
    fragment = refreshed.one(key).draft.splitlines()[0]
    assert accepted.one(key).human.startswith(FIRST)
    assert accepted.one(key).human[len(FIRST) :].strip() == fragment
    concurrent = _compare(group, accepted, key)
    expected = [FIRST, accepted.one(key).human, concurrent.one(key).human]
    history(group, concurrent, key, expected)
    unconfirmed = request(concurrent.revision, version=3, sourceVersion=1, confirmed=False)
    _denied(group, concurrent, key, unconfirmed, "restorations")
    restored = change(group, concurrent, key, "restorations", sourceVersion=1, confirmed=True)
    history(group, restored, key, [*expected, FIRST])
    return restored, key


def _check_first(group: Group, page: Book, key: str) -> None:
    path = _endpoint(page, key)
    query = {"revision": page.revision}
    denied(group.other.get(path + "/versions", params=query), 403, "FORBIDDEN")
    form = request(page.revision, version=page.one(key).version, action="save", text=SECOND)
    denied(group.other.put(path, json=form), 403, "FORBIDDEN")
    stage = route(page, "stages/4/confirmations")
    denied(group.first.post(stage, json=request(page.revision, confirmed=True)), 409, CONFLICT)
    locked(group.peer, tables(group.peer, page), 5)


def finalize(group: Group, page: Book, key: str) -> Book:
    """核验占位和最后一章门禁，全章逐一确认后再正式解锁阶段五。"""
    current = change(group, page, key, action="save", text=SECOND + PLACEHOLDER, confirmed=True)
    assert PLACEHOLDER in current.one(key).placeholders
    current = change(group, current, key, action="save", text=SECOND, confirmed=True)
    assert not current.one(key).placeholders
    for section in page.sections:
        if section.id == key or section.confirmed:
            continue
        if section.mode == "text" and not current.one(section.id).human:
            current = change(group, current, section.id, action="save", text="人工核实本章。")
        current = change(group, current, section.id, "confirmations", confirmed=True)
    _check_first(group, current, key)
    current = change(group, current, key, "confirmations", confirmed=True)
    assert all(s.confirmed for s in current.sections)
    final = book(group.peer, confirm(group, current, 4))
    assert final.states[:4] == ["confirmed"] * 4
    if page.states[4:] == ["needs_review", "needs_review"]:
        assert final.states[4:] == ["needs_review", "needs_review"]
    else:
        assert final.states[4:] == ["not_started", "locked"]
    return final


def rollback(group: Group, final: Book, key: str) -> Book:
    """以正式请求回退。原本未启动和锁定的所有下游阶段同样需要复核。"""
    before = versions(group.peer, final, key)
    restored = change(group, final, key, "restorations", sourceVersion=1, confirmed=True)
    assert restored.states[4] == "needs_review" and not restored.one(key).confirmed
    assert restored.states[3:] == ["in_progress", "needs_review", "needs_review"]
    history(group, restored, key, [v.text for v in before] + [FIRST])
    locked(group.first, tables(group.first, restored), 6)
    locked(group.peer, tables(group.peer, restored), 5)
    return restored
