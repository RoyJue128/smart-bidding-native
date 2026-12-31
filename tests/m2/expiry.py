"""在临时库中验证证书到期对索引记录和检索排序的不同影响。
用同一版本的日期前移代表跨日存量，不修改宿主机时钟或线上数据。
"""

from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone

import httpx
from psycopg.types.json import Jsonb

from apps.api.domain.library import Embedder, Library, Vector
from apps.api.repositories.database import Unit
from tests.m2.materials import certificate
from tests.m2.service import Group
from tests.m2.wire import ASSETS, Asset, hits, read, request, upload, wait, write

ZONE = timezone(timedelta(hours=8))
PRIORITY = "无人机红外检测合格"
BACKUP = "无人机检测"


def _register(client: httpx.Client, until: date, title: str, code: str) -> Asset:
    doc = certificate(until)
    original = write(client, ASSETS, upload(doc, title, category="qualification"))
    wait(client, original)
    path = f"{ASSETS}/{original.id}"
    fields = {"code": code, "issuer": "样本检测中心", "expires": until.isoformat()}
    receipt = write(
        client, path, request(original.revision, confirmed=True, fields=fields), "PATCH"
    )
    wait(client, receipt)
    item = read(client.get(path), Asset)
    assert (item.id, item.revision, item.status) == (original.id, receipt.revision, "ready")
    return item


def _yesterday(group: Group, item: Asset, yesterday: date) -> None:
    # 已经入索引的证书在次日仍是原版本。保持块与向量不变，只改变权威日期供排序前核验。
    with group.db.begin(group.account.uid) as tx:
        assert isinstance(tx, Unit)
        current = tx.entry("asset", item.id, True)
        fields = tuple(
            replace(f, value=yesterday.isoformat()) if f.name == "expires" else f
            for f in current.fields
        )
        assert fields != current.fields
        # 常规详情读取本身会触发物理清理。只在隔离库同步日期字段，先核实候选视图。
        changed = tx.conn.execute(
            """update public.kb_assets set
               structured_meta=jsonb_set(structured_meta,'{expires}',to_jsonb(%s::text)),
               field_values=%s where org_id=%s and id=%s and version=%s""",
            (
                yesterday.isoformat(),
                Jsonb([asdict(f) for f in fields]),
                tx.actor.org,
                item.id,
                item.revision,
            ),
        )
        assert changed.rowcount == 1
        assert not tx.conn.execute(
            """select from private.eligible_sources
               where org_id=%s and kind='asset' and id=%s""",
            (tx.actor.org, item.id),
        ).fetchone()
        saved = tx.entry("asset", item.id, True)
        assert saved.revision == item.revision and saved.blocks == current.blocks
        assert tx.file_object(saved.file_id)


def _best(group: Group, vector: Vector, wanted: Asset) -> None:
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Library)
        # 同一查询向量，分开验证无关键词命中和两路合并。让失效记录在筛选前稳居首位。
        for term in ("ZXQ-EXPIRE-NO-MATCH", PRIORITY):
            rows = tx.search("asset", term, vector, 1)
            assert len(rows) == 1
            assert (rows[0].id, rows[0].revision) == (wanted.id, wanted.revision)
    best = hits(group.peer, PRIORITY, "asset", 1)
    assert len(best) == 1 and (best[0].id, best[0].revision) == (wanted.id, wanted.revision)


def expiry(group: Group, engine: Embedder) -> None:
    """在同一业务日内比较临期、到期当日和跨日失效，核对物理撤索引和跨组织隔离。"""
    today = datetime.now(ZONE).date()
    yesterday = today - timedelta(days=1)
    counts = group.counts
    owner = group.account.uid
    expired = _register(group.first, yesterday, "到期留档", "CERT-OLD")
    assert expired.risk == "expired" and not counts(owner, "asset", expired.id)
    secondary = _register(group.first, today + timedelta(days=1), BACKUP, "CERT-SECOND")
    other = _register(group.other, today, PRIORITY, "CERT-OTHER")
    first = _register(group.first, today, PRIORITY, "CERT-FIRST")
    assert secondary.expiry == first.expiry == other.expiry == "expiring"
    for uid, item in ((owner, first), (owner, secondary), (group.other_uid, other)):
        assert counts(uid, "asset", item.id) == {item.revision: 3}
    vector = engine.embed(PRIORITY + " code CERT-FIRST")
    _best(group, vector, first)
    _yesterday(group, first, yesterday)
    assert counts(owner, "asset", first.id) == {first.revision: 3}
    _best(group, vector, secondary)
    assert not counts(owner, "asset", first.id)
    with group.db.begin(owner) as tx:
        assert isinstance(tx, Unit)
        assert tx.file_object(tx.entry("asset", first.id).file_id)
    assert read(group.peer.get(f"{ASSETS}/{first.id}"), Asset).risk == "expired"
    assert counts(owner, "asset", secondary.id) == {secondary.revision: 3}
    assert counts(group.other_uid, "asset", other.id) == {other.revision: 3}
    assert hits(group.other, PRIORITY, "asset", 1)[0].id == other.id
    assert datetime.now(ZONE).date() == today
