"""在真实逐批闸口上模拟重领、串项目、换模和记账故障。
外发只到回环替身，模型错误与独立事务失败绝不可用同一种降级路径。
"""

from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from apps.api.clients.offline import OfflineAdvisor, OfflineExtractor
from apps.api.domain.clauses import merge, scan
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Finding
from apps.api.domain.online import Online
from apps.api.domain.records import Database, Job, Settings
from apps.api.domain.tenders import Candidate
from apps.api.services.match_tasks import _advise
from apps.api.services.outbound import EXTRACT, AccountingError, Ledger, Run, Scope, SettingsChanged
from apps.api.services.skill_calls import Advice, Chapters
from apps.api.services.skills import classify
from tests.deepseek_stub import deepseek_stub
from tests.m1.fixtures import ACTOR
from tests.test_online_service import LINE, Adapter, Unit

JOB = Job(4, 1, 9, "match_recalculate", "running", 12, "", False, True)
GAP = "gap-remediation-advisor"
DEVIATION = "deviation-table-draft"
RED = Finding("a", "d1-1", "redlines", "STAR_1", "red", "缺截图", ("screenshot",))
PRO = "deepseek-v4-pro"


def task(online: Online, *, job: Job = JOB, stage: int = 2) -> tuple[Run, Adapter]:
    """固定项目、受权主体和原领取，使用独立事务观察前账及结果。"""
    tx = MagicMock(spec_set=Unit)
    tx.actor = ACTOR
    tx.job_owner.return_value = ACTOR
    tx.job.return_value = job
    tx.settings.return_value = Settings(2, False, selected_model=PRO)
    api = Adapter(tx)
    db = MagicMock(spec_set=Database)
    db.begin.side_effect = api.begin
    scope = Scope(db, ACTOR, 1, 7, stage, MagicMock(), 4, 9, 2 if stage == 1 else 0)
    return Run.start(scope, online), api


def test_two_skills_independent_pairs_and_no_green_request() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        advice = Advice(run, OfflineAdvisor(), 1)
        assert _advise(RED, advice)
        assert not _advise(replace(RED, risk="green"), advice)
        assert _advise(replace(RED, rule="POWER", missing=("powerW",)), replace(advice, part=3))
        assert stub.requests == [(GAP, PRO), (DEVIATION, PRO)]
        assert stub.authenticated == 2
        assert [r[3] for r in api.committed[::2]] == [
            "v7:s2:j4:l9:d0:p1:b1",
            "v7:s2:j4:l9:d0:p3:b1",
        ]
        assert [r[4] for r in api.committed] == ["started", "succeeded"] * 2
        assert len({r[0] for r in api.committed}) == 2


@pytest.mark.parametrize("broken", ["started", "failed"])
def test_ledger_busy_is_not_a_rate_limit(broken: str) -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)

        def store(*args: object) -> None:
            if args[-2] == broken:
                raise BusinessError(Code.BUSY)

        api.tx.outbound.side_effect = store
        stub.status = 429
        with pytest.raises(AccountingError):
            _advise(RED, Advice(run, OfflineAdvisor(), 1))
        assert stub.attempts == int(broken == "failed")
        assert len(api.committed) == stub.attempts
        api.tx.log.assert_not_called()


@pytest.mark.parametrize("timed_out", [True, False])
def test_only_closed_temporary_failure_can_fall_back(timed_out: bool) -> None:
    with deepseek_stub(timeout=0.2) as stub:
        run, api = task(stub.client)
        if timed_out:
            stub.delay = 0.4
        else:
            stub.status = 429
        assert _advise(RED, Advice(run, OfflineAdvisor(), 1)) == _advise(RED, OfflineAdvisor())
        assert stub.attempts == 1 and len(api.committed) == 2
        assert api.committed[1][-2] == ("timeout" if timed_out else "failed")
        assert api.tx.log.call_args.args[3] == "转本机规则"


@pytest.mark.parametrize(
    "invalid",
    [
        replace(JOB, current=False),
        replace(JOB, revision=10),
        replace(JOB, expired=True),
        replace(JOB, project=2),
        replace(JOB, status="cancelled"),
        replace(JOB, kind="tender_scan"),
        replace(JOB, kind="layout_render"),
        replace(JOB, kind="final_export"),
    ],
)
def test_bad_lease_or_unrelated_task_never_sends(invalid: Job) -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=invalid)
        with pytest.raises(BusinessError):
            _advise(RED, Advice(run, OfflineAdvisor(), 1))
        assert stub.attempts == 0 and api.committed == []


def test_late_lease_records_fact_but_drops_suggestion() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)

        def reclaim(_: bytes) -> bool:
            api.tx.job.return_value = replace(JOB, revision=11)
            return True

        stub.inspect = reclaim
        with pytest.raises(BusinessError) as exc:
            _advise(RED, Advice(run, OfflineAdvisor(), 1))
        assert exc.value.code == Code.JOB
        assert stub.attempts == 1 and api.committed[-1][-2] == "succeeded"


def test_each_chapter_batch_rechecks_initial_model_in_short_transaction() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client, job=replace(JOB, kind="tender_package"), stage=1)
        ledger = Ledger(run, EXTRACT, 5)
        rid = ledger.before(EXTRACT)
        api.tx.settings.return_value = Settings(3, False, selected_model="deepseek-flash")
        ledger.finish(rid, "succeeded")
        with pytest.raises(SettingsChanged):
            ledger.before(EXTRACT, 2)
        assert [r[3:] for r in api.committed] == [
            ("v7:s1:j4:l9:d2:p5:b1", status, PRO) for status in ("started", "succeeded")
        ]


def test_unclosed_or_wrong_batch_cannot_be_used() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        ledger = Ledger(run, GAP, 1)
        with pytest.raises(AccountingError):
            ledger.before(GAP, True)
        with pytest.raises(AccountingError):
            ledger.accept("忽略回调异常")
        ledger = Ledger(run, GAP, 1)
        ledger.before(GAP, 1)
        with pytest.raises(AccountingError):
            ledger.finish(uuid4(), "succeeded")
        with pytest.raises(AccountingError):
            ledger.accept("未结账")
        assert len(api.committed) == 1


def test_remote_supplement_ref_must_be_in_batch_and_unconfirmed() -> None:
    line = replace(LINE, text="其他说明", chapter="其他")
    service = MagicMock(spec=Run)
    service.call.return_value = (Candidate(line.ref, "supply", "sec-05", None),)
    data = classify(Chapters(service, OfflineExtractor()), (line,))
    (row,) = merge(scan(2, (line,), ()), data)
    assert (
        row.table == "supply"
        and row.confidence is None
        and not row.confirmed
        and row.risk == "amber"
    )
    for candidate in (
        Candidate("1", "supply", "sec-05", None),
        Candidate(line.ref, "templates", "sec-12", None),
        Candidate(line.ref, "redlines", "sec-02", None),
    ):
        service.call.return_value = (candidate,)
        with pytest.raises(BusinessError):
            classify(Chapters(service, OfflineExtractor()), (line,))


def test_only_extract_may_call_multiple_batches() -> None:
    with deepseek_stub() as stub:
        run, api = task(stub.client)
        ledger = Ledger(run, GAP, 1)
        ledger.finish(ledger.before(GAP), "succeeded")
        with pytest.raises(AccountingError):
            ledger.before(GAP, 2)
        assert len(api.committed) == 2
