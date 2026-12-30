"""在同一临时数据库里比较规则更新前后的项目、匹配依据和报价版本。
单独构造归档和终审状态作排除对照，不以这些记录替代真实定稿验收。
"""

from dataclasses import dataclass
from decimal import Decimal
from unittest.mock import patch
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Matching
from apps.api.domain.records import Project
from apps.api.domain.workflow import States
from apps.api.repositories.database import Unit
from scripts.dev.local_stack import Stack
from tests.m1.scenarios import _create
from tests.m2.rules import _audit, _form, _rules, _save
from tests.m2.service import Group
from tests.m2.wire import LOGS, RECORDS, RULES, Change, Form, Rules, denied
from tests.m3.projects import locked
from tests.m3.wire import tables
from tests.m4.prices import offer, save
from tests.m4.wire import Match, fetch, project
from tests.test_matching_rls import archive_control


@dataclass(frozen=True, repr=False)
class Snapshot:
    project: Project
    current: Matching | None
    versions: tuple[tuple[object, ...], ...]
    counts: tuple[int, int]


def _read(group: Group, uid: UUID, key: int) -> Snapshot:
    with group.db.begin(uid) as unit:
        assert isinstance(unit, Unit)
        item = unit.project(key)
        match = unit.matching(key)
        args = (unit.actor.org, key)
        versions = unit.conn.execute(
            """select revision,rule_version,status,basis,total_wan,parts_wan
               from private.match_snapshots
               where org_id=%s and project_id=%s order by revision,id""",
            args,
        ).fetchall()
        counts = unit.conn.execute(
            """select
                 (select count(*) from public.clause_matches where org_id=%s and project_id=%s),
                 (select count(*) from public.bid_pricing_items where org_id=%s and project_id=%s)
            """,
            args * 2,
        ).fetchone()
        assert counts and len(counts) == 2
        findings, lines = counts
        assert type(findings) is int and type(lines) is int
        if match:
            assert (match.revision, match.rule_version, match.status, match.basis) == versions[-1][
                :4
            ]
            if match.offer.rows:
                assert versions[-1][4:] == (Decimal("462.00"), Decimal("52.44"))
            assert len(match.basis) == 64
        else:
            assert not versions and counts == (0, 0)
        return Snapshot(item, match, tuple(versions), (findings, lines))


def _control(group: Group, item: Match, status: str) -> int:
    # 人工设置只用于此轮已匹配的临时对照，不让控制组也经历规则重算。
    assert status in {"review", "abandoned", "terminal"}
    with group.db.begin(group.account.uid) as unit:
        assert isinstance(unit, Unit)
        args = (unit.actor.org, item.id)
        if status == "terminal":
            updated = unit.conn.execute(
                """update public.project_stage_states set state='confirmed',
                   confirmed_by=%s,confirmed_at=clock_timestamp()
                   where org_id=%s and project_id=%s and stage_no=6""",
                (unit.actor.uid, *args),
            )
        else:
            updated = unit.conn.execute(
                "update public.projects set status=%s where org_id=%s and id=%s", (status, *args)
            )
        assert updated.rowcount == 1
    return item.id


def _controls(stack: Stack, group: Group) -> dict[tuple[UUID, int], Snapshot]:
    owner = group.account.uid
    client = group.first
    archived = save(client, project(client, "同组织归档对照"), offer())
    archive_control(stack, group.account, archived.id)
    other = save(group.other, project(group.other, "组织隔离对照"), offer())
    keys = [
        (owner, archived.id),
        (group.other_uid, other.id),
        (owner, _create(client, uuid4(), "未上传文件对照")["id"]),
    ]
    for status in ("abandoned", "terminal"):
        control = save(client, project(client, "排除对照" + status), offer())
        keys.append((owner, _control(group, control, status)))
    return {pair: _read(group, *pair) for pair in keys}


def _changed(group: Group, before: Snapshot) -> Match:
    after = _read(group, group.peer_uid, before.project.id)
    assert after.project.revision == before.project.revision + 1
    assert after.versions[:-1] == before.versions and after.current
    assert after.current.rule_version == 1 and after.current.revision == after.project.revision
    assert after.current.package == "1" and after.current.findings
    assert after.counts == (
        before.counts[0] + len(after.current.findings),
        before.counts[1] + len(after.current.offer.rows),
    )
    key = Change(id=after.project.id, revision=after.project.revision)
    item = fetch(group.peer, key)
    assert item.ruleVersion == 1 and item.status == "ready"
    assert item.findings and item.states[1] != "confirmed"
    if before.current:
        assert before.current.basis != after.current.basis
        assert before.current.offer == after.current.offer
        item.finding("LIMIT", "amber")
        assert item.totals.totalWan == "462.00"
    locked(group.peer, tables(group.peer, item), 3)
    return item


def _rollback(group: Group, body: Form, prior: Rules, original: list[Snapshot]) -> None:
    # 首个项目已执行真实写入后，第二个写入受控失败。必须连同规则版本一起回滚。
    save_snapshot = Unit.save_matching
    written: list[int] = []

    def interrupt(
        unit: Unit, state: Matching, states: States, request: UUID | None = None
    ) -> Matching:
        written.append(state.project)
        if len(written) == 2:
            raise BusinessError(Code.OFFLINE)
        return save_snapshot(unit, state, states, request)

    with patch.object(Unit, "save_matching", interrupt):
        failed = group.first.put(RULES, json=body)
    assert failed.status_code == 503
    assert written == [item.project.id for item in original[:2]]
    assert _rules(group.peer) == prior
    for item in original:
        assert _read(group, group.peer_uid, item.project.id) == item


def _rule_records(group: Group, body: Form, events: set[int], expected: list[int]) -> None:
    # 台账摘要用空格拼接类型和标识，数据库保留独立列。逐一核实同一请求恰好各一条。
    identifier = body["requestId"]
    assert isinstance(identifier, str)
    actions = [("更新校验规则", "设置", "规则")]
    actions.extend(("校验规则重算", "项目", str(key)) for key in expected)
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        rows = tx.conn.execute(
            """select action,target_type,target_id from public.audit_logs
               where org_id=%s and actor_id=%s and request_id=%s and result='成功'""",
            (tx.actor.org, group.account.uid, UUID(identifier)),
        ).fetchall()
    assert sorted(rows) == sorted(actions)
    recorded = _audit(group.first) - events
    entries = RECORDS.validate_json(group.first.get(LOGS).content)
    updates = [(r.action, r.target) for r in entries if r.id in recorded]
    assert sorted(updates) == sorted((name, f"{kind} {key}") for name, kind, key in actions)


def recompute(stack: Stack, group: Group) -> None:
    """核实从 95% 调到 90% 对适用项目的真实影响、重复保存和排除项不变。"""
    client = group.first
    prior = _rules(client)
    assert prior.revision == 0 and _rules(group.other) == prior
    active = save(client, project(client, "同组织在编"), offer())
    active.finding("LIMIT", "green")
    review = save(client, project(client, "同组织复核"), offer())
    _control(group, review, "review")
    empty = project(client, "首次匹配对照")
    controls = _controls(stack, group)
    expected = sorted([active.id, review.id, empty.id])
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Unit)
        assert tx.matchable_projects() == expected
    eligible = [_read(group, group.account.uid, key) for key in expected]
    assert eligible[-1].current is None
    events = _audit(client)
    body = _form(prior, prior.certWarnDays, "90")
    _rollback(group, body, prior, eligible)
    _save(client, body, 1)
    _rule_records(group, body, events, expected)
    denied(client.put(RULES, json=_form(prior, 60, "80")), 409, "STALE_VERSION")
    for before in eligible:
        _changed(group, before)
    for key, value in controls.items():
        assert _read(group, *key) == value
    assert _rules(group.other) == prior
