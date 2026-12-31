"""使用已登录的同组织第二位成员复核持久化版本，不依赖生产响应推算结果。
核对任务、租约、快照和请求审计。测试只输出固定检查点。
"""

from dataclasses import replace
from hashlib import sha256
from uuid import UUID

import pytest

from apps.api.domain.authoring import Book as Stored
from apps.api.domain.errors import BusinessError
from apps.api.repositories.database import Unit
from tests.m2.service import Group
from tests.m2.wire import LOGS, Change, Form, Receipt
from tests.m5.materials import FIRST, SECOND
from tests.m5.wire import Book, versions


def stored(group: Group, item: Change) -> Stored:
    """核实来源与匹配确认随本版延续，同项目、当前包、当前规则和快照缺一不可。"""
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        current = unit.project(item.id)
        tender = unit.tender(item.id)
        match = unit.matching(item.id)
        value = unit.authoring(item.id)
        assert match and value and tender
        assert (
            current.revision == value.revision == tender.revision == match.revision == item.revision
        )
        assert current.states[:2] == ("confirmed", "confirmed") and match.status == "confirmed"
        assert tender.package == match.package == value.package == "1"
        assert value.project == match.project == tender.project == item.id
        rows = unit.conn.execute(
            """select s.package_ref,s.rule_version,m.basis from private.section_snapshots s
               join private.match_snapshots m on (m.org_id,m.project_id,m.id)=
                 (s.org_id,s.project_id,s.match_snapshot_id)
               where s.org_id=%s and s.project_id=%s and s.revision=%s and m.revision=s.revision
               order by s.id desc limit 1""",
            (unit.actor.org, item.id, item.revision),
        ).fetchall()
        assert rows == [("1", match.rule_version, match.basis)]
        return value


def lease(group: Group, ticket: Receipt, kind: str) -> Stored:
    """在真实技能返回前验证原领取者可续租，同组织其他人和旧领取版本均无权续租。"""
    state = stored(group, ticket)
    assert state.job == ticket.job and state.task == kind
    with group.db.begin(group.account.uid) as unit:
        assert isinstance(unit, Unit)
        job = unit.job(ticket.job, True)
        assert job.current and not job.expired and job.status == "running"
        unit.renew_authoring_job(job.id, job.revision)
        assert unit.job(job.id).revision == job.revision
    for uid, version in ((group.peer_uid, job.revision), (group.account.uid, job.revision - 1)):
        with pytest.raises(BusinessError), group.db.begin(uid) as unit:
            assert isinstance(unit, Unit)
            unit.renew_authoring_job(job.id, version)
    return state


def published(group: Group, ticket: Receipt, pending: Stored) -> Stored:
    """核实任务同版完成，只准规划插入子节点或起草更新目标章草稿相关字段。"""
    result = stored(group, ticket)
    assert result.job == ticket.job and not result.task and not result.target
    assert result.basis == pending.basis
    with group.db.begin(group.peer_uid) as unit:
        assert unit.job(ticket.job).status == "succeeded"
    current = {s.id: s for s in result.sections}
    for old in pending.sections:
        now = current[old.id]
        if old.id == pending.target:
            assert now.draft and now == replace(
                old, draft=now.draft, history=now.history, hints=now.hints
            )
        else:
            assert old == now
    if pending.task == "chapter_draft":
        assert pending.nodes == result.nodes and len(result.sections) == len(pending.sections)
    else:
        prior = {node.id for node in pending.nodes}
        assert tuple(n for n in result.nodes if n.id in prior) == pending.nodes
        assert all(n.parent for n in result.nodes if n.id not in prior)
    return result


def history(group: Group, page: Book, key: str, expected: list[str]) -> None:
    """以独立 UTF-8 摘要检查公开版本、数据库正文与不可改写历史。"""
    wanted = [(i, sha256(text.encode()).hexdigest()) for i, text in enumerate(expected, 1)]
    readback = versions(group.peer, page, key)
    assert [s.text for s in readback] == expected
    assert [(s.version, s.digest) for s in readback] == wanted
    assert page.one(key).human == expected[-1]
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        snapshots = unit.section_versions(page.id, key)
        assert [(s.version, s.digest) for s in snapshots] == wanted
        assert [s.text for s in snapshots] == expected
        rows = unit.conn.execute(
            """select s.version,s.content_sha256,s.confirmed,v.version,v.content_sha256,v.saved_by
               from public.bid_sections s join public.bid_section_versions v on v.section_id=s.id
               where s.org_id=%s and s.project_id=%s and s.section_ref=%s and s.active
                 and s.content_sha256=%s order by v.version""",
            (unit.actor.org, page.id, key, wanted[-1][1]),
        ).fetchall()
        assert [row[3:5] for row in rows] == wanted
        assert all(row[:3] == (*wanted[-1], page.one(key).confirmed) for row in rows)
        assert all(row[5] in {group.peer_uid, group.account.uid} for row in rows)


def recorded(group: Group, form: Form, action: str | None = None) -> None:
    """只按原发起人、本组织和请求号确认有业务操作和成功结果。"""
    rid = form["requestId"]
    assert isinstance(rid, str)
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        rows = unit.conn.execute(
            """select action,result from public.audit_logs
               where org_id=%s and actor_id=%s and request_id=%s""",
            (unit.actor.org, group.account.uid, UUID(rid)),
        ).fetchall()
        assert len(rows) == 1 and rows[0][0] and rows[0][1] == "成功"
        if action:
            assert rows[0][0] == action


def offline(group: Group) -> None:
    """分别复读业务和外发台账，不能把业务操作记成外部请求。"""
    for client in (group.first, group.other):
        reply = client.get(LOGS, params={"kind": "outbound"})
        assert reply.status_code == 200 and reply.json() == []
        business = client.get(LOGS)
        assert business.status_code == 200
        assert FIRST.strip().splitlines()[0] not in business.text and SECOND not in business.text


def bindings(group: Group, page: Book) -> None:
    """把当前章每份引用还原为同一版本的组织、章节、对象、版本和页。"""
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Unit)
        rows = unit.conn.execute(
            """select s.section_ref,b.purpose,coalesce(b.asset_id,b.history_id),
                      b.source_version,b.page_no,b.chunk_index
               from public.bid_sections s join private.section_bindings b
               on (b.org_id,b.project_id,b.snapshot_id,b.section_id)=
                 (s.org_id,s.project_id,s.snapshot_id,s.id)
               where s.org_id=%s and s.project_id=%s and s.active
               and b.purpose in ('material','history')""",
            (unit.actor.org, page.id),
        ).fetchall()
        expected = [
            (c.id, "material", a.id, a.revision, a.page) for c in page.sections for a in c.assets
        ]
        assert expected
        expected.extend(
            (c.id, "history", a.id, a.revision, a.page) for c in page.sections for a in c.history
        )
        assert sorted(row[:5] for row in rows) == sorted(expected)
        for row in (entry for entry in rows if entry[1] == "history"):
            indexes = unit.conn.execute(
                """select chunk_index from private.section_history
                       where org_id=%s and id=%s and version=%s and page_no=%s""",
                (unit.actor.org, *row[2:5]),
            ).fetchall()
            assert indexes and row[5] == (indexes[0][0] if len(indexes) == 1 else None)
