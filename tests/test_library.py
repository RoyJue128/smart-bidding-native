# 用固定业务日期和合成识别字段验证企业资料的确定性规则。
# 不依赖真实时间、OCR 运行时、外部文件或数据库。
from datetime import date, timedelta

import pytest

from apps.api.domain.certificates import expiry, low, parsed_fields, reviewed
from apps.api.domain.contracts import missing
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import FieldValue, Rules

TODAY = date(2026, 5, 6)


@pytest.mark.parametrize(
    ("offset", "expected"), [(-1, "expired"), (0, "expiring"), (60, "expiring"), (61, "valid")]
)
def test_expiry_boundary(offset: int, expected: str) -> None:
    assert expiry((TODAY + timedelta(days=offset)).isoformat(), TODAY, 60) == expected


def test_expiry_sample() -> None:
    assert expiry("2026-03-01", TODAY, 60) == "expired"
    assert expiry("", TODAY, 60) == "unknown"
    assert expiry("2026-02-30", TODAY, 60) == "unknown"


def test_confidence() -> None:
    assert low("0") and low("84.99")
    assert not low("85.00") and not low("100")
    for invalid in ("-1", "100.01", "NaN", "1e1", "0.0001", ""):
        with pytest.raises(BusinessError):
            low(invalid)


def test_contract_pages() -> None:
    fields = {"code": "PERF-006", "stamp": "1", "date": "2", "scope": ""}
    assert missing(fields, Rules().required_contract_pages) == ("scope",)
    assert not missing(fields, ("stamp", "date"))
    with pytest.raises(BusinessError):
        reviewed("contract", dict(fields, scope="3"), 2, ())


@pytest.mark.parametrize(
    "category", ["company", "qualification", "product", "template", "contract"]
)
def test_review_needs_all_fields(category: str) -> None:
    fields = parsed_fields(category, (), 1)
    assert fields and all(low(field.confidence) for field in fields)
    with pytest.raises(BusinessError):
        reviewed(category, {}, 1, fields)


def test_review_and_metadata() -> None:
    field = FieldValue("code", "候选", "84.99", 2)
    inputs = parsed_fields("company", (field,), 2)
    form = {"code": "已核对", "issuer": "模拟机构", "expires": "2028-02-29"}
    fields = reviewed("company", form, 2, inputs)
    assert fields[0] == FieldValue("code", "已核对", "84.99", 2)
    for invalid in (dict(form, confidence="100"), dict(form, expires="2027-02-29")):
        with pytest.raises(BusinessError):
            reviewed("company", invalid, 2, inputs)
    for bad in ((field, field), (FieldValue("code", "a", "99", 3),)):
        with pytest.raises(BusinessError):
            parsed_fields("company", bad, 2)


@pytest.mark.parametrize("lose", [False, True])
def test_renewal_joins_before_publish(lose: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from threading import Event

    from apps.api.services.library_lease import LeaseLost, LeaseWatch

    intervals: list[float] = []
    called = Event()

    def renew() -> None:
        called.set()
        if lose:
            raise RuntimeError("synthetic")

    watch = LeaseWatch(renew)

    def wait(seconds: float) -> bool:
        intervals.append(seconds)
        return len(intervals) > 1

    monkeypatch.setattr(watch.stop, "wait", wait)
    if lose:
        with pytest.raises(LeaseLost), watch:
            assert called.wait(2)
    else:
        with watch:
            assert called.wait(2)
    assert intervals[0] == 20
    assert not watch.thread.is_alive() and watch.stop.is_set()


def test_renewal_stops_on_processing_error() -> None:
    from apps.api.services.library_lease import LeaseWatch

    watch = LeaseWatch(lambda: None)
    with pytest.raises(RuntimeError, match="synthetic"), watch:
        raise RuntimeError("synthetic")
    assert watch.stop.is_set() and not watch.thread.is_alive()


def test_current_rules_recompute_without_stale_risk() -> None:
    from apps.api.domain.certificates import warnings
    from apps.api.domain.library import Entry

    fields = (FieldValue("expires", "2026-06-05", "85.00", 1),)
    item = Entry(
        "asset",
        "示例",
        "application/pdf",
        category="qualification",
        status="ready",
        pages=1,
        fields=fields,
    )
    assert warnings(item, Rules(), TODAY) == ("expiring", (), "expiring")
    assert warnings(item, Rules(cert_warn_days=29), TODAY) == ("valid", (), "valid")
    assert warnings(item, Rules(), date(2026, 6, 6)) == ("expired", (), "expired")


@pytest.mark.parametrize(("offset", "indexed"), [(-1, False), (0, True), (60, True), (61, True)])
def test_publication_expiry(offset: int, indexed: bool) -> None:
    """以中国标准时间零点发布，过期仅留档，撤旧索引且不能重新入库。"""
    from dataclasses import replace
    from datetime import UTC, datetime
    from unittest.mock import MagicMock, patch
    from uuid import UUID

    from apps.api.domain.library import Block, Entry, Library
    from apps.api.domain.records import Database, Job
    from apps.api.domain.workflow import Actor
    from apps.api.services import catalog, library_tasks

    end = (TODAY + timedelta(days=offset)).isoformat()
    original = Entry(
        "asset",
        "合成证书",
        "application/pdf",
        id=1,
        job=2,
        status="indexing",
        category="qualification",
        fields=(FieldValue("expires", end, "95", 1),),
    )
    result = replace(original, status="ready", blocks=(Block("expires", end, 1),))
    vectors = ((1.0,) * 1536,)
    actor = Actor(UUID(int=1), 1, "成员一")
    job = Job(2, None, 3, "asset_index", "running", 10, "更新索引", False, True)
    db = MagicMock(spec=Database)
    tx = MagicMock(spec=Library)
    db.begin.return_value.__enter__.return_value = tx
    tx.actor = actor
    tx.job_owner = MagicMock(return_value=actor)
    tx.job.return_value = job
    tx.job_entry.return_value = original
    tx.save_entry.return_value = result
    tx.rules.return_value = Rules()
    midnight = datetime(2026, 5, 5, 16, tzinfo=UTC)
    with patch.object(catalog, "datetime") as clock:
        clock.now.side_effect = midnight.astimezone
        library_tasks._publish(db, actor, job.id, job.revision, original, result, vectors, "")
    tx.save_entry.assert_called_once_with(result)
    tx.unindex.assert_called_once_with("asset", 1)
    if indexed:
        tx.index_entry.assert_called_once_with(result, vectors)
    else:
        tx.index_entry.assert_not_called()
    tx.transition.assert_called_once_with(job, "succeeded", "资料处理完成", 100)
