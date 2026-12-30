"""按组织、输入版和任务核实终审事务。只读状态、代号和校验后的文件元数据。
保留旧决定，禁止用撤下历史的动作撤回正式成品。
"""

from uuid import UUID

from apps.api.repositories.database import Unit
from tests.m2.service import Group
from tests.m2.wire import Form
from tests.m7.wire import Archive, Page


def _receipts(unit: Unit, args: tuple[int, UUID, UUID]) -> list[tuple[int]]:
    rows = unit.conn.execute(
        """select count(*) from private.operations where org_id=%s and actor_id=%s
        and request_id=%s""",
        args,
    ).fetchall()
    [(value,)] = rows
    assert type(value) is int
    return [(value,)]


def retry_audit(group: Group, body: Form, accepted: bool) -> None:
    """同一请求先被拒后成功，独立核对审计、回执与决定，不输出任何理由。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        args = (tx.actor.org, group.account.uid, UUID(str(body["requestId"])))
        rows = tx.conn.execute(
            """select action,result,strpos(row_to_json(a)::text,'此风险')=0
               from public.audit_logs a where org_id=%s and actor_id=%s and request_id=%s
               order by id""",
            args,
        ).fetchall()
        results = ["已拒绝", "成功"] if accepted else ["已拒绝"]
        assert rows == [("终审逐项豁免", result, True) for result in results]
        # own_receipts 仅允许本人读取回执。同组织其他成员可见审计与决定，但不能读取该回执。
        assert _receipts(tx, args) == [(0,)]
        with group.db.begin(group.account.uid) as owner:
            assert isinstance(owner, Unit)
            receipts = _receipts(owner, args)
            assert receipts == [(int(accepted),)]
        decisions = tx.conn.execute(
            """select count(*) from public.review_decisions where org_id=%s and reviewer_id=%s
            and request_id=%s""",
            args,
        ).fetchall()
        assert decisions == receipts


def _published_log(tx: Unit, owner: UUID, page: Page, job: object) -> None:
    if page.status in {"exporting", "published"}:
        assert type(job) is int
        logs = tx.conn.execute(
            """select a.actor_id=%s, s.id from public.audit_logs a
            left join public.export_snapshots s on s.org_id=a.org_id and s.created_by=a.actor_id
            and s.created_at=a.created_at and s.job_id=%s and s.project_id=%s
            where a.org_id=%s and a.action='发布正式定稿' and a.result='成功'
            and a.target_type='任务' and a.target_id=%s""",
            (owner, job, page.id, tx.actor.org, str(job)),
        ).fetchall()
        assert logs == ([(True, page.snapshot)] if page.status == "published" else [])


def journal(group: Group, page: Page) -> None:
    """按扫描隔离事件与决定。半成品或重放均不得产生第二份发布记录。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        args = (tx.actor.org, page.id, page.inputRevision, page.review)
        phases = tx.conn.execute(
            """select status,job_id from private.review_events where org_id=%s
               and project_id=%s and input_revision=%s and review_id=%s order by id""",
            args,
        ).fetchall()
        expected = ["processing", "ready", "exporting", "published"]
        assert [s for s, j in phases] == expected[: expected.index(page.status) + 1]
        assert all(j == page.review for _, j in phases[:2])
        assert all(j != page.review for _, j in phases[2:])
        rows = tx.conn.execute(
            """select decision,id,issue_ref from public.review_decisions where org_id=%s
             and project_id=%s and input_revision=%s and review_id=%s order by id""",
            args,
        ).fetchall()
        assert [(i, r) for d, i, r in rows if d == "waive"] == sorted(
            (row.waiver.id, row.id) for row in page.issues if row.waiver
        )
        assert sum(d == "publish" for d, i, r in rows) == int(page.status == "published")
        published = tx.conn.execute(
            """select s.id,s.job_id,s.package_ref,s.proof_id,s.claim_revision,j.revision,j.status
            from public.export_snapshots s join public.async_jobs j
             on (s.org_id,s.job_id)=(j.org_id,j.id)
            where s.org_id=%s and s.project_id=%s and s.input_revision=%s and s.review_id=%s""",
            args,
        ).fetchall()
        _published_log(tx, group.account.uid, page, phases[-1][1])
        if page.status != "published":
            assert not published
            return
        [(identifier, job, package, proof, claim, revision, state)] = published
        assert (identifier, job, package, proof) == (
            page.snapshot,
            phases[-1][1],
            page.package,
            page.proofId,
        )
        assert type(claim) is int and revision == claim + 1 and state == "succeeded"
        _bindings(tx, page)


def _bindings(tx: Unit, page: Page) -> None:
    files = tx.conn.execute(
        """select o.format,o.byte_count,o.sha256 from private.export_objects o
         join public.file_objects f
         on (o.org_id,o.project_id,o.file_id)=(f.org_id,f.project_id,f.id)
         where o.org_id=%s and o.project_id=%s and o.input_revision=%s and o.snapshot_id=%s
         and f.active and f.object_key=o.object_key order by o.format""",
        (tx.actor.org, page.id, page.inputRevision, page.snapshot),
    ).fetchall()
    assert files == [(f.format, f.size, f.digest) for f in page.files]


def archived(group: Group, receipt: Archive) -> None:
    """直接查唯一归档项，验证副本所属历史、格式、正式来源以及投标日期未补写。"""
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        rows = tx.conn.execute(
            """select a.mode,a.snapshot_id,a.history_id,a.job_id,a.format,a.copy_id,
                h.file_id,h.submitted_at,a.created_at is not null,o.file_id,
                (o.byte_count,o.sha256)=(a.byte_count,a.sha256)
                from private.project_archives a left join public.history_bids h
                on (a.org_id,a.history_id)=(h.org_id,h.id)
                left join private.export_objects o on (a.org_id,a.snapshot_id,a.format)=
                (o.org_id,o.snapshot_id,o.format) where a.org_id=%s and a.project_id=%s
                and a.revision=%s""",
            (tx.actor.org, receipt.id, receipt.revision),
        ).fetchall()
        [row] = rows
        assert row[:4] == (receipt.mode, receipt.snapshot, receipt.history, receipt.job)
        assert row[7] is None and row[8] is True
        if receipt.mode == "submitted":
            assert row[5] == row[6] and row[5] != row[9] and row[10] is True
        else:
            assert row[4:7] == (None, None, None)
