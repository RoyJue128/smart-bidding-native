"""由服务层创建本机归档，浏览器和 HTTP 客户端只通过正式接口上传。
区分允许显示的历史元数据和可被检索复用的已清洗内容。
"""

from uuid import uuid4

from apps.api.domain.library import Library
from apps.api.services.history import archive
from tests.m2.assets import remove
from tests.m2.materials import LEGACY, history, pdf
from tests.m2.service import Group
from tests.m2.wire import (
    HISTORY,
    LOGS,
    RECORDS,
    Bid,
    Listing,
    Receipt,
    denied,
    hits,
    preview,
    read,
    request,
    upload,
    wait,
    write,
)

TERM = "设备巡检"


def _system(group: Group) -> Receipt:
    result = group.first.post(
        "/api/projects", json={"requestId": str(uuid4()), "title": "样本归档"}
    )
    project = read(result, Receipt, 202)
    sample = pdf(
        "final",
        ("第一章 售后服务", "甲方：" + LEGACY[0], "设备巡检和故障处理"),
        ("第二章 售后保障", "为" + LEGACY[0] + "提供保修服务"),
        ("第三章 其他", "巡检由另一家未核实公司负责"),
    )
    with group.db.begin(group.account.uid) as tx:
        actor = tx.actor
    raw = archive(
        group.db,
        actor,
        group.app.state.storage,
        uuid4(),
        project.id,
        "系统归档样本",
        sample.body,
        sample.mime,
        outcome="won",
    )
    receipt = Receipt.model_validate(raw)
    # 入口直接入队，读取任务前先验证未清洗时的可见性。
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Library)
        pending = tx.entry("history", receipt.id)
        assert not pending.sanitized and not pending.blocks
    assert not group.counts(group.peer_uid, "history", receipt.id)
    assert not hits(group.peer, TERM, "history")
    return receipt


def _local(group: Group) -> Receipt:
    form = upload(
        history(), LEGACY[1], outcome="submitted", bidCode=LEGACY[2], submittedAt=LEGACY[4]
    )
    forged = {**form, "source": "system_archive"}
    denied(group.first.post(HISTORY, json=forged), 422, "INVALID_REQUEST")
    accepted = write(group.first, HISTORY, form)
    assert write(group.first, HISTORY, form) == accepted
    return accepted


def _ready(group: Group, receipt: Receipt) -> Bid:
    wait(group.first, receipt)
    path = f"{HISTORY}/{receipt.id}"
    item = read(group.peer.get(path), Bid)
    assert item.id == receipt.id and item.revision == receipt.revision
    assert item.sanitized and item.status == "ready" and item.blocks
    assert group.counts(group.peer_uid, "history", item.id) == {item.revision: len(item.blocks)}
    for part in item.blocks:
        assert 1 <= part.page <= item.pages and part.text.strip()
        assert all(marker not in part.text + part.chapter for marker in LEGACY)
    denied(group.other.get(path), 403, "FORBIDDEN")
    query = {"revision": receipt.revision, "page": 1}
    denied(group.other.get(path + "/previews", params=query), 403, "FORBIDDEN")
    return item


def _results(group: Group, first: Bid, second: Bid) -> None:
    listed = read(group.first.get(HISTORY), Listing[Bid])
    stats = listed.stats
    assert len(listed.items) == stats.total == 2 and stats.won == 1
    assert stats.submitted == int(second.outcome == "submitted")
    assert stats.lost == int(second.outcome == "lost")
    for item in (first, second):
        for params in ({"source": item.source}, {"outcome": item.outcome}, {"keyword": item.title}):
            result = read(group.peer.get(HISTORY, params=params), Listing[Bid])
            assert result.items == [item] and result.stats == stats
    assert read(group.other.get(HISTORY), Listing[Bid]).stats.total == 0


def _update(group: Group, original: Bid) -> Bid:
    path = f"{HISTORY}/{original.id}"
    form = request(original.revision, confirmed=True, outcome="lost")
    denied(group.first.patch(path, json={**form, "confirmed": False}), 422, "INVALID_REQUEST")
    updated = _ready(group, write(group.peer, path, form, "PATCH"))
    assert updated.id == original.id and updated.outcome == "lost"
    assert updated.source == original.source
    stale = request(original.revision, confirmed=True, outcome="won")
    denied(group.first.patch(path, json=stale), 409, "STALE_VERSION")
    return updated


def _search(group: Group, item: Bid) -> None:
    rows = hits(group.peer, "服务", "history", 30)
    found = [row for row in rows if row.id == item.id]
    assert found and all(row.revision == item.revision for row in found)
    assert all(
        any(row.page == block.page and row.text == block.text for block in item.blocks)
        for row in found
    )
    assert all(marker not in row.text for marker in LEGACY for row in rows)
    assert not hits(group.other, "服务", "history")


def _unresolved(group: Group) -> None:
    sample = pdf(
        "uncertain", ("第一章 巡检", "巡检由待核公司负责"), ("第二章 配送", "收货人未确认")
    )
    form = upload(sample, "未核清的样本", outcome="submitted")
    receipt = write(group.first, HISTORY, form)
    wait(group.first, receipt)
    item = read(group.peer.get(f"{HISTORY}/{receipt.id}"), Bid)
    assert item.status == "blocked" and not item.sanitized and not item.blocks
    assert not group.counts(group.peer_uid, "history", item.id)
    assert all(row.id != item.id for row in hits(group.peer, "巡检", "history"))
    remove(group, HISTORY, item)


def _pages(group: Group, item: Bid) -> None:
    assert item.pages == 3 and {b.page for b in item.blocks} == {1, 2}
    assert any(b.page == 1 and TERM in b.text for b in item.blocks)
    assert any(b.page == 2 and "【甲方】" in b.text and "保修" in b.text for b in item.blocks)
    assert all("未核实" not in b.text for b in item.blocks)
    rows = hits(group.peer, "保修", "history")
    assert any(row.id == item.id and row.page == 2 and "保修" in row.text for row in rows)
    assert all(row.page != 3 and "未核实" not in row.text for row in rows)
    assert preview(group.peer, HISTORY, item, 1) != preview(group.peer, HISTORY, item, 2)
    assert preview(group.first, HISTORY, item, 3)


def history_bids(group: Group) -> None:
    """核对两种来源、三种结果及清洗后召回。误授权、旧版可见或删除未撤索引即失败。"""
    system = _ready(group, _system(group))
    assert system.source == "system_archive" and system.outcome == "won"
    _pages(group, system)
    _search(group, system)
    local = _ready(group, _local(group))
    assert local.source == "local_upload" and local.outcome == "submitted"
    assert local.bidCode == LEGACY[2] and local.submittedAt == LEGACY[4]
    text = "".join(part.text for part in local.blocks)
    assert "服务记录" in text
    assert all(
        marker in text
        for marker in ("【甲方】", "【项目名称】", "【项目编号】", "【报价】", "【日期】")
    )
    assert preview(group.peer, HISTORY, local, 1) != preview(group.first, HISTORY, local, 1)
    _results(group, system, local)
    _search(group, local)
    changed = _update(group, local)
    _results(group, system, changed)
    _search(group, changed)
    remove(group, HISTORY, changed)
    assert not group.counts(group.peer_uid, "history", changed.id)
    assert all(row.id != changed.id for row in hits(group.peer, "服务", "history"))
    assert read(group.first.get(HISTORY), Listing[Bid]).items == [system]
    _unresolved(group)


def audit(group: Group) -> None:
    """核对两库变更有脱敏审计，离线无外发，其他组织不能查看本轮操作。"""
    response = group.first.get(LOGS)
    records = RECORDS.validate_json(response.content)
    assert response.status_code == 200 and records
    assert all(
        marker not in response.text for marker in (*LEGACY, "CERT-004", "PERF-006", "机械故障检修")
    )
    operations = [row.action for row in records if row.result == "成功"]
    for action in ("上传资料", "复核资料", "替换资料", "更新投标结果", "更新校验规则"):
        assert action in operations
    removed = [row.target for row in records if row.action == "撤下资料" and row.result == "成功"]
    assert sum(target.startswith("企业资料 ") for target in removed) == 1
    assert sum(target.startswith("历史投标书 ") for target in removed) == 2
    assert len(set(removed)) == 3
    others = RECORDS.validate_json(group.other.get(LOGS).content)
    assert not {row.id for row in others}.intersection(row.id for row in records)
    outbound = group.first.get(LOGS, params={"kind": "outbound"})
    assert outbound.status_code == 200 and outbound.json() == []
