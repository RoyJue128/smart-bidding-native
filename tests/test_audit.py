"""检查业务回执、审计和离线设置的事务边界。
这里只观察仓储调用，跨组织读写与不可删除性另在隔离数据库验证。
"""

from uuid import uuid4

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Settings
from tests.m1.fixtures import login, workbench

MODE = "/api/settings/offline-modes"
RECORDS = "/api/settings/records"


def test_offline_change_receipt_and_audit_are_bound_to_request() -> None:
    key = uuid4()
    payload = {"requestId": str(key), "revision": 2, "offline": True}
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        tx.reset_mock()
        tx.settings.return_value = Settings(2, False)
        first = client.put(MODE, json=payload)
        assert first.status_code == 200 and first.json() == {"revision": 3}
        tx.before.assert_called_once()
        fingerprint = tx.before.call_args.args[1]
        tx.receipt.assert_called_once_with(key, fingerprint, {"revision": 3})
        tx.before.return_value = first.json()
        repeated = client.put(MODE, json=payload)
        assert repeated.status_code == 200 and repeated.json() == first.json()
        tx.save_mode.assert_called_once_with(True, 3)
        tx.log.assert_called_once_with(key, "切换离线模式", "设置/离线", "成功")
        assert not any(call[0] == "outbound" for call in tx.method_calls)


def test_conflicting_request_does_not_append_another_version() -> None:
    key = uuid4()
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        tx.reset_mock()
        tx.before.side_effect = BusinessError(Code.DUPLICATE)
        result = client.put(MODE, json={"requestId": str(key), "revision": 0, "offline": False})
        assert result.status_code == 409 and result.json()["code"] == "REQUEST_CONFLICT"
        tx.save_mode.assert_not_called()
        tx.receipt.assert_not_called()
        tx.log.assert_called_once_with(key, "切换离线模式", "设置/离线", "已拒绝")


@pytest.mark.parametrize("kind", ["audit", "outbound"])
def test_read_only_records_have_bounded_history(kind: str) -> None:
    with workbench() as (client, tx, _):
        assert login(client).status_code == 200
        tx.records.return_value = []
        for days in (1, 365):
            result = client.get(RECORDS, params={"kind": kind, "days": days})
            assert result.status_code == 200 and result.json() == []
            tx.records.assert_called_with(kind == "outbound", days)
        for days in (0, 366):
            assert client.get(RECORDS, params={"kind": kind, "days": days}).status_code == 422
        assert tx.records.call_count == 2
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert client.request(method, RECORDS).status_code in (405, 422)
        assert tx.log.call_count == 1
