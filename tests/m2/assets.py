"""企业资料验收。用真实上传、跨成员复核、替换和删除核对索引可见性。
手工复核输入独立于提取结果，不依据生产风险值改写预期。
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx

from tests.m2.materials import Upload, certificate, contract, pdf, scan
from tests.m2.rules import verify_rules
from tests.m2.service import Group
from tests.m2.wire import (
    ASSETS,
    Asset,
    Change,
    Entry,
    Listing,
    Receipt,
    check_footer,
    denied,
    hits,
    preview,
    read,
    request,
    upload,
    wait,
    write,
)

CATEGORIES = {"company", "qualification", "contract", "product", "template"}


def _item(client: httpx.Client, item: Receipt) -> Asset:
    found = read(client.get(f"{ASSETS}/{item.id}"), Asset)
    assert (found.id, found.revision) == (item.id, item.revision)
    return found


def _pending(group: Group, category: str, document: Upload, title: str) -> Asset:
    form = upload(document, title, category=category)
    receipt = write(group.first, ASSETS, form)
    wait(group.first, receipt)
    item = _item(group.peer, receipt)
    assert item.category == category and item.status == "pending_review"
    assert not group.counts(group.peer_uid, "asset", item.id)
    assert all(hit.id != item.id for hit in hits(group.first, title, "asset"))
    return item


def _review(group: Group, item: Asset, fields: dict[str, str]) -> Asset:
    path = f"{ASSETS}/{item.id}"
    form = request(item.revision, confirmed=True, fields=fields)
    denied(group.peer.patch(path, json={**form, "confirmed": False}), 422, "INVALID_REQUEST")
    receipt = write(group.peer, path, form, "PATCH")
    assert receipt.id == item.id
    wait(group.first, receipt)
    return _item(group.first, receipt)


def _certificate(until: date) -> dict[str, str]:
    return {"code": "CERT-004", "issuer": "样本检测中心", "expires": until.isoformat()}


def _documents(group: Group) -> None:
    scan_item = _pending(group, "qualification", scan(), "扫描报告")
    assert any(field.value and field.confidence is not None for field in scan_item.fields)
    # 必须由无文本层图片识别出独立预标值。人工填写的内容不作 OCR 证据。
    expected = {"code": "CERT-004", "expires": "2026-03-01"}
    assert any(
        field.value == expected.get(field.name)
        and field.confidence is not None
        and Decimal(field.confidence) > 0
        for field in scan_item.fields
    )
    for field in scan_item.fields:
        assert 1 <= field.page <= scan_item.pages
        assert field.low == (field.confidence is None or Decimal(field.confidence) < Decimal("85"))
    expired = _review(group, scan_item, _certificate(date(2026, 3, 1)))
    assert expired.expiry == expired.risk == "expired"
    assert not group.counts(group.peer_uid, "asset", expired.id)
    assert all(hit.id != expired.id for hit in hits(group.peer, "CERT-004", "asset"))
    missing = _pending(group, "contract", contract(), "缺页合同")
    assert missing.pages == 2
    assert missing.risk == "missing" and missing.missing == ["scope"]
    located = {field.name: field.value for field in missing.fields}
    assert located["stamp"] == "1" and located["date"] == "2"
    checked = _review(
        group,
        missing,
        {
            "code": "PERF-006",
            "stamp": "1",
            "date": "2",
            "scope": "",
        },
    )
    assert checked.risk == "missing" and checked.missing == ["scope"]
    pages = {field.name: field.page for field in checked.fields}
    assert pages["stamp"] == 1 and pages["date"] == 2
    _pages(group, checked)
    until = datetime.now(timezone(timedelta(hours=8))).date() + timedelta(days=60)
    warning = _pending(group, "company", certificate(until), "临期证照")
    verify_rules(group.first, group.peer, group.other, _review(group, warning, _certificate(until)))


def _pages(group: Group, item: Asset) -> None:
    url = f"{ASSETS}/{item.id}/previews"
    first = preview(group.first, ASSETS, item, 1)
    peer = preview(group.peer, ASSETS, item, 1)
    second = preview(group.first, ASSETS, item, 2)
    assert first != peer and first != second
    check_footer(first, "内部管理员", 1)
    check_footer(peer, "投标专员", 1)
    check_footer(second, "内部管理员", 2)
    query = {"revision": item.revision, "page": 1}
    denied(group.other.get(url, params=query), 403, "FORBIDDEN")
    denied(group.first.get(url, params={**query, "path": "invalid"}), 422, "INVALID_REQUEST")
    denied(group.first.get(url, params={**query, "page": 0}), 422, "INVALID_REQUEST")


def remove(group: Group, endpoint: str, item: Entry) -> None:
    """按对象和当前版本试删，检查二次确认、幂等、组织授权及预览撤销。"""
    url = f"{endpoint}/{item.id}"
    form = request(item.revision, confirmed=True)
    unconfirmed = request(item.revision, confirmed=False)
    denied(group.first.request("DELETE", url, json=unconfirmed), 422, "INVALID_REQUEST")
    denied(group.other.request("DELETE", url, json=form), 403, "FORBIDDEN")
    for _ in range(2):
        receipt = read(group.first.request("DELETE", url, json=form), Change)
        assert receipt.id == item.id and receipt.revision == item.revision + 1
    denied(group.peer.get(url), 403, "FORBIDDEN")
    params = {"page": 1, "revision": item.revision}
    denied(group.peer.get(url + "/previews", params=params), 403, "FORBIDDEN")


def replace_and_remove(group: Group, item: Asset) -> None:
    """替换并撤下当前项，旧版本、旧预览或已删除索引可见即失败。"""
    assert group.counts(group.peer_uid, "asset", item.id) == {item.revision: 1}
    new = pdf("replacement", ("电池存储维护", "备用电源的存放和充放电记录"))
    form = upload(new, "新版公共方案", item.revision, category="template", replaceId=item.id)
    denied(group.first.post(ASSETS, json=form), 422, "INVALID_REQUEST")
    accepted = write(group.first, ASSETS, {**form, "confirmed": True})
    assert accepted.id == item.id
    assert not group.counts(group.peer_uid, "asset", item.id)
    stale = {**request(item.revision), "fields": {"summary": "过期修改"}, "confirmed": True}
    path = f"{ASSETS}/{item.id}"
    denied(group.peer.patch(path, json=stale), 409, "STALE_VERSION")
    params = {"page": 1, "revision": item.revision}
    denied(group.peer.get(path + "/previews", params=params), 409, "STALE_VERSION")
    wait(group.peer, accepted)
    assert all(hit.id != item.id for hit in hits(group.peer, "检修", "asset"))
    active = _review(group, _item(group.peer, accepted), {"summary": "电池存储维护和充放电记录"})
    current = hits(group.peer, "电池存储", "asset")
    same = [row for row in current if row.id == item.id]
    assert same and all(row.revision == active.revision for row in same)
    assert group.counts(group.peer_uid, "asset", item.id) == {active.revision: 1}
    remove(group, ASSETS, active)
    assert not group.counts(group.peer_uid, "asset", item.id)
    assert all(row.id != active.id for row in hits(group.peer, "电池存储", "asset"))


def assets(group: Group) -> tuple[Asset, Asset]:
    """上传并复核五类资料，返回相关项和干扰项。隔离或状态不符即失败。"""
    _documents(group)
    document = pdf("parts", ("供应商产品参数", "螺纹紧固件规格和尺寸"))
    product = _pending(group, "product", document, "配件参数")
    noise = _review(
        group,
        product,
        {
            "supplier": "样本供应方",
            "model": "M8",
            "parameters": "螺纹紧固件螺距和螺帽尺寸",
        },
    )
    plan = pdf("service", ("售后服务方案", "机械故障检修和损坏零件更换"))
    template = _pending(group, "template", plan, "售后服务")
    match = _review(group, template, {"summary": "机械故障检修，派出技术人员更换损坏零件"})
    assert match.status == noise.status == "ready"
    result = read(group.peer.get(ASSETS), Listing[Asset])
    assert {item.category for item in result.items} == CATEGORIES
    assert result.stats.total == len(result.items) == 5
    denied(group.other.get(f"{ASSETS}/{match.id}"), 403, "FORBIDDEN")
    assert read(group.other.get(ASSETS), Listing[Asset]).stats.total == 0
    return match, noise
