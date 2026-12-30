"""独立读回当前版、成书快照和物理文件引用，分开检查成品发布与人工确认。
不通过通用原件入口读取排版文件，滞后任务按实际动作和请求号核对审计。
"""

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Layout
from apps.api.repositories.database import Unit
from tests.m2.service import Group


def _checked(tx: Unit, item: Layout) -> int:
    [record] = tx.conn.execute(
        """select c.input_revision,c.render_revision,c.job_id,c.snapshot_id,c.status,
           c.last_diff_chars,c.last_diff_verified_at,s.revision
           from public.layout_configs c join private.current_layouts l on l.id=c.id
           join private.section_snapshots s on (s.org_id,s.project_id,s.id)=
           (c.org_id,c.project_id,c.snapshot_id) where c.org_id=%s and c.project_id=%s""",
        (tx.actor.org, item.project),
    ).fetchall()
    revision, render, job, snapshot, status, chars, verified, source = record
    assert isinstance(snapshot, int) and isinstance(revision, int)
    assert snapshot > 0 and revision == source == item.revision
    assert render == revision - int(item.status == "confirmed") and job == item.job
    assert item.status == status and (verified is None) == (item.proof is None)
    expected = sum(p.added + p.deleted for p in item.proof.comparisons) if item.proof else None
    assert chars == expected and isinstance(render, int)
    return render


def bindings(group: Group, item: Layout) -> tuple[int, ...]:
    """按本版任务核对文件代号、状态、字节数、版本与摘要。通用原件解析必须拒绝。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        revision = _checked(tx, item)
        rows = tx.conn.execute(
            """select a.file_id,a.format,a.byte_count,a.sha256,a.render_revision,f.active,
               f.revision,a.object_key=f.object_key from private.layout_artifacts a
               join public.file_objects f
               on (a.org_id,a.project_id,a.file_id)=(f.org_id,f.project_id,f.id)
               where a.org_id=%s and a.project_id=%s and a.job_id=%s order by a.format""",
            (tx.actor.org, item.project, item.job),
        ).fetchall()
        expected = [(k, v) for k, v in (("docx", item.docx), ("pdf", item.pdf)) if v]
        ids: list[int] = []
        for record, (kind, entry) in zip(rows, expected, strict=True):
            identifier, *meta = record
            assert isinstance(identifier, int)
            assert meta == [kind, entry.size, entry.digest, revision, True, revision, True]
            with pytest.raises(BusinessError) as caught:
                tx.file_object(identifier)
            assert caught.value.code == Code.DENIED
            ids.append(identifier)
        return tuple(ids)


def events(group: Group, job: int) -> list[tuple[str, str]]:
    """只读本任务的两类动作，区分失败、检查点和最后一次成功发布。"""
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Unit)
        rows = tx.conn.execute(
            """select action,result from public.audit_logs where org_id=%s and actor_id=%s
            and target_type='任务' and target_id=%s and action in ('保存排版检查点','排版复验')
            order by id""",
            (tx.actor.org, tx.actor.uid, str(job)),
        ).fetchall()
        return [(str(a), str(b)) for a, b in rows]


def retained(group: Group, prior: Layout) -> None:
    """旧版不再出现在当前视图，原任务证明仍保留追溯。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        assert prior.proof
        result = tx.conn.execute(
            """select c.details->'proof'->>'digest',l.id from public.layout_configs c
               left join private.current_layouts l on l.id=c.id
               where c.org_id=%s and c.project_id=%s and c.input_revision=%s""",
            (tx.actor.org, prior.project, prior.revision),
        ).fetchall()
        assert result == [(prior.proof.digest, None)]
