"""仅为本机空组织写入合成的企业资料和已清洗的历史参照。
所有写入经过正式上传和复核接口，不创建项目，不替人工确认任何投标阶段。
"""

from datetime import date

import httpx

from tests.m2.expiry import _register
from tests.m2.materials import LEGACY, Upload, _certificate, history, pdf
from tests.m2.wire import ASSETS, HISTORY, Asset, Bid, read, request, upload, wait, write
from tests.m4.evidence import REPORT
from tests.m4.materials import agreement, profile

EXPIRED = date(2026, 3, 1)
VALID = date(2036, 6, 30)
CONTROL = "CERT-DEMO"


def _material(
    client: httpx.Client, category: str, document: Upload, title: str, fields: dict[str, str]
) -> Asset:
    item = write(client, ASSETS, upload(document, title, category=category))
    wait(client, item)
    path = f"{ASSETS}/{item.id}"
    original = read(client.get(path), Asset)
    assert original.status == "pending_review" and original.revision == item.revision
    form = request(item.revision, confirmed=True, fields=fields)
    receipt = write(client, path, form, "PATCH")
    wait(client, receipt)
    result = read(client.get(path), Asset)
    assert result.status == "ready" and result.revision == receipt.revision
    return result


def seed(client: httpx.Client) -> None:
    """在临时成员会话准备到期对照、六份合同和历史块。证据与预标不一致即中止。"""
    expired = _register(client, EXPIRED, REPORT + "过期样本", "CERT-004")
    assert expired.risk == "expired"
    lines = tuple(text.replace("CERT-004", CONTROL) for text in _certificate(VALID))
    fields = {"code": CONTROL, "issuer": "样本检测中心", "expires": VALID.isoformat()}
    valid = _material(client, "qualification", pdf("valid", lines), REPORT + "合成有效件", fields)
    assert valid.risk == "valid"
    for row in profile().contracts_performance:
        fields = {
            "code": row.code,
            "stamp": "1",
            "date": "2",
            "scope": "3" if row.has_scope_page else "",
        }
        result = _material(client, "contract", agreement(row), "同类业绩" + row.code, fields)
        assert result.missing == ([] if row.has_scope_page else ["scope"])
    form = upload(
        history(), LEGACY[1], outcome="submitted", bidCode=LEGACY[2], submittedAt=LEGACY[4]
    )
    ticket = write(client, HISTORY, form)
    wait(client, ticket)
    bid = read(client.get(f"{HISTORY}/{ticket.id}"), Bid)
    assert bid.source == "local_upload" and bid.sanitized and bid.blocks
    assert all(text not in part.text + part.chapter for text in LEGACY for part in bid.blocks)
