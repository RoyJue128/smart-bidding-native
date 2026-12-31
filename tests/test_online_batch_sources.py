"""从原任务重试到保存和六表回读，核实逐条来源与逐批终账。
仅用合成材料与回环替身，另验旧补遗和人工确认在等价重算后的兼容性。
"""

import json
from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
from unittest.mock import MagicMock

import pytest

from apps.api.domain.decisions import allowed, validate
from apps.api.domain.library import Rules
from apps.api.domain.matches import Decision, Offer
from apps.api.domain.records import Record
from apps.api.domain.tenders import Delta
from apps.api.domain.workflow import Stage
from apps.api.services import matching, rules
from apps.api.services.match_state import Context, basis, load
from tests.test_effective_changes import ACTOR, OFFER, REQUEST, SECOND, _setup
from tests.test_online_batch_retry import NOTICE, TERM, _fail
from tests.test_online_service import PROJECT, STATE
from tests.test_online_tender_retry import BOX, JOB, P, _done, _line, _retry, fixture


@pytest.mark.parametrize(
    "scores,sources,confidence",
    [
        ((None, "61.00"), ("rule", "ai"), ("80.00", "61.00")),
        (("999.00", "61.00"), ("rule", "ai"), ("80.00", "61.00")),
        ((None, None), ("rule", "rule"), ("80.00", "80.00")),
        (("80.00", "95.00"), ("ai", "ai"), ("80.00", "80.00")),
    ],
    ids=["omitted", "mixed", "empty", "accepted-at-local-cap"],
)
def test_only_accepted_suggestions_have_ai_source(
    scores: tuple[str | None, str | None],
    sources: tuple[str, str],
    confidence: tuple[str, str],
) -> None:
    lines = (_line(1, TERM), _line(2, TERM))
    with fixture(lines) as (client, stub, api):

        def respond(raw: bytes) -> bool:
            facts = json.loads(json.loads(raw)["messages"][1]["content"])["data"]["facts"]
            candidates = [
                {"ref": fact["ref"], "cue": fact["cue"], "confidence": score}
                for fact, score in zip(facts, scores, strict=True)
                if score is not None
            ]
            stub.content = json.dumps({"candidates": candidates})
            return True

        stub.inspect = respond
        _retry(client)
        _done(client)
        assert stub.attempts == stub.authenticated == 1
        assert [entry[4] for entry in api.committed] == ["started", "succeeded"]
        assert NOTICE not in client.get(JOB).json()["step"]
        saved = api.tx.tender.return_value.clauses
        rows = client.get(P + "/tables?revision=7").json()["tables"]["supply"]
        assert tuple(row.line for row in saved) == lines
        assert [row["anchorId"] for row in rows] == ["d2-1", "d2-2"]
        assert all(not row["confirmed"] and not row["fallback"] for row in rows)
        assert tuple(row.confidence for row in saved) == confidence
        assert tuple(row["confidence"] for row in rows) == confidence
        observed = (tuple(row.source for row in saved), tuple(row["source"] for row in rows))
        assert observed == (sources, sources)


@pytest.mark.parametrize("status,terminal", [(200, "rejected"), (504, "timeout"), (429, "failed")])
def test_recovery_audit_keeps_the_actual_ledger_outcome(status: int, terminal: str) -> None:
    with fixture((_line(1, TERM),)) as (client, stub, api):
        _fail(stub, 1, status)
        _retry(client)
        _done(client)
        assert stub.attempts == 1
        assert [entry[4] for entry in api.committed] == ["started", terminal]
        actions = [call.args[1:] for call in api.tx.log.call_args_list]
        assert actions.count(("模型建议未采用", "任务/4", "转本机规则")) == 1
        if terminal != "timeout":
            assert not any("超时" in str(action) for action in actions)
        # 用已提交的终账构造仓储投影，确认正式台账接口原样区分三类结果。
        _, _, skill, segment, result, model = api.committed[-1]
        api.tx.records.return_value = [
            Record(
                1,
                datetime(2026, 1, 1, tzinfo=UTC),
                "合成",
                str(skill),
                str(segment),
                str(result),
                str(model),
            )
        ]
        records = client.get("/api/settings/records?kind=outbound").json()
        api.tx.records.assert_called_once_with(True, 30)
        assert [record["result"] for record in records] == [terminal]
        (row,) = api.tx.tender.return_value.clauses
        assert row.fallback and row.source == "rule" and row.confidence is None
        assert NOTICE in client.get(JOB).json()["step"]


def test_legacy_addendum_basis_ignores_default_marks_only() -> None:
    before = STATE.clauses[0]
    line = replace(before.line, text="资格要求以本次补遗为准")
    after = replace(before, id="d3-1", document=3, line=line, text=line.text)
    doc = replace(STATE.documents[0], id=3, file_id=5, kind="addendum", digest="1" * 64)
    delta = Delta("replace", before, after)
    old = replace(
        STATE, revision=0, documents=(*STATE.documents, doc), clauses=(after,), changes=(delta,)
    )
    raw = asdict(old)
    change = raw["changes"][0]
    for row in (raw["clauses"][0], change["before"], change["after"]):
        assert row.pop("fallback") is False
        assert row.pop("isolated") is False
    restored = BOX.validate_python(raw)
    ctx = Context(
        MagicMock(), PROJECT, replace(restored, revision=PROJECT.revision), Rules(), None, None
    )
    parts = [raw, "None", asdict(ctx.rules), asdict(Offer()), []]
    previous = sha256(json.dumps(parts, sort_keys=True, allow_nan=False).encode()).hexdigest()
    assert basis(ctx, Offer(), ()) == previous
    for marked in (
        replace(delta, before=replace(before, fallback=True)),
        replace(delta, after=replace(after, fallback=True)),
    ):
        changed = replace(ctx.tender, changes=(marked,))
        assert basis(replace(ctx, tender=changed), Offer(), ()) != previous


@pytest.mark.parametrize("threshold", ["89", "96"])
def test_rule_refresh_ignores_old_advice_marker_but_rechecks_risk(threshold: str) -> None:
    db, tx = _setup(SECOND)
    tx.rules.return_value = Rules(limit_warn_pct="90")
    old = matching.calculate(load(tx, 5, 2, 0), OFFER, ())
    (item,) = old.findings
    assert item.risk == "amber"
    choice = Decision(item.id, "manual_note", "已核对合成报价")
    validate(item, choice)
    assert allowed(old.findings, (choice,))
    tx.matching.return_value = replace(
        old,
        revision=2,
        status="confirmed",
        decisions=(choice,),
        findings=(replace(item, advice="请核对限价", fallback=True),),
    )
    tx.save_rules.side_effect = lambda value: setattr(tx.rules, "return_value", value)
    rules.save(db, ACTOR, REQUEST, Rules(limit_warn_pct=threshold))
    tx.save_matching.assert_called_once()
    saved, states = tx.save_matching.call_args.args
    assert saved.rule_version == 1 and saved.revision == 3
    (current,) = saved.findings
    assert not current.fallback and not current.advice
    if threshold == "89":
        assert current == item and saved.status == "confirmed"
        assert saved.decisions == (choice,) and states == SECOND
    else:
        assert current.risk == "green" and saved.status == "ready"
        assert not saved.decisions and states == (Stage.CONFIRMED,) + (Stage.REVIEW,) * 5
