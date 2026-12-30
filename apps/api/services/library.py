# 管理两库的创建、替换、复核、状态修改和撤下，事务内撤销旧索引并挂接任务。
# 对象写入私桶，原件不进入数据库日志、任务载荷或 API 响应。
import hashlib
import logging
from dataclasses import asdict, replace
from datetime import date
from uuid import UUID, uuid4

from apps.api.domain.certificates import FIELDS, reviewed
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry as Entry
from apps.api.domain.library import Library, Storage
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import change
from apps.api.services.catalog import library, version

OUTCOMES = {"won", "submitted", "lost"}
_LOG = logging.getLogger(__name__)


def _enqueue(tx: Library, item: Entry, request: UUID, step: str) -> Receipt:
    kind = f"{item.kind}_{step}"
    identifier = tx.library_job(item, request, kind)
    job = tx.job(identifier, True)
    current = tx.job_entry(identifier, True)
    if (
        not job.current
        or job.kind != kind
        or job.status != "queued"
        or owner(tx, identifier) != tx.actor
        or current.job != identifier
        or current.id != item.id
        or current.kind != item.kind
        or current.revision != item.revision
    ):
        raise BusinessError(Code.DENIED)
    return {"id": item.id, "revision": item.revision, "job": identifier}


def _check(item: Entry) -> None:
    if not 1 <= len(item.title.strip()) <= 120 or item.kind not in ("asset", "history"):
        raise BusinessError(Code.BAD)
    if item.kind == "asset" and item.category not in FIELDS:
        raise BusinessError(Code.BAD)
    if item.kind == "history" and (item.outcome not in OUTCOMES or len(item.bid_code) > 120):
        raise BusinessError(Code.BAD)
    if item.submitted_at is not None:
        try:
            if date.fromisoformat(item.submitted_at).isoformat() != item.submitted_at:
                raise BusinessError(Code.BAD)
        except ValueError:
            raise BusinessError(Code.BAD) from None


def _prepare(tx: Library, item: Entry, expected: int, confirmed: bool) -> Entry:
    if item.project is not None:
        tx.project(item.project, True)
    if not item.id:
        if expected != 0 or confirmed:
            raise BusinessError(Code.BAD)
        return item
    if item.kind != "asset" or confirmed is not True:
        raise BusinessError(Code.BAD)
    previous = version(tx, item.kind, item.id, expected, lock=True)
    if previous.category != item.category:
        raise BusinessError(Code.BAD)
    tx.unindex(item.kind, item.id)
    return replace(item, revision=previous.revision + 1)


def ingest(
    db: Database,
    actor: Actor,
    storage: Storage,
    request: UUID,
    item: Entry,
    content: bytes,
    *,
    expected: int = 0,
    confirmed: bool = False,
) -> Receipt:
    """按成员、资料元数据和内容建档，返回版本及任务号。格式、授权或版本不符抛业务异常。"""
    _check(item)
    key = f"orgs/{actor.org}/{uuid4().hex}"
    uploaded = False
    finished = False
    payload = [asdict(item), expected, confirmed, hashlib.sha256(content).hexdigest()]

    def perform(unit: Transaction) -> Receipt:
        nonlocal uploaded, finished
        tx = library(unit)
        new = _prepare(tx, item, expected, confirmed)
        storage.put(actor, key, content, item.mime)
        uploaded = True
        saved = tx.save_entry(new, key)
        if saved.kind != new.kind or saved.revision != new.revision or saved.file_id < 1:
            raise BusinessError(Code.STALE)
        result = _enqueue(tx, saved, request, "parse")
        finished = True
        return result

    category = "企业资料" if item.kind == "asset" else "历史投标书"
    target = category + "/" + (str(item.id) if item.id else "")
    try:
        return change(
            db, actor, request, "替换资料" if item.id else "上传资料", target, payload, perform
        )
    except Exception:
        # 提交结果不确定时保留私有对象，绝不能删除可能已绑定的原件。
        if uploaded and not finished:
            _discard(storage, actor, key)
        raise


def _discard(storage: Storage, actor: Actor, key: str) -> None:
    try:
        storage.discard(actor, key)
    except Exception:
        _LOG.error('{"event":"unbound_object_cleanup_failed"}')


def review(
    db: Database,
    actor: Actor,
    request: UUID,
    identifier: int,
    revision: int,
    fields: dict[str, str],
) -> Receipt:
    """按成员和当前版本完成整项复核，返回索引任务。非法字段、过期或状态不符拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        tx = library(unit)
        item = version(tx, "asset", identifier, revision, lock=True)
        if item.status not in {"pending_review", "ready", "blocked"}:
            raise BusinessError(Code.JOB)
        values = reviewed(item.category, fields, item.pages, item.fields)
        new = replace(
            item, revision=revision + 1, fields=values, blocks=(), status="indexing", job=None
        )
        tx.unindex(item.kind, item.id)
        return _enqueue(tx, tx.save_entry(new), request, "index")

    return change(
        db, actor, request, "复核资料", f"企业资料/{identifier}", [revision, fields], perform
    )


def mark(
    db: Database, actor: Actor, request: UUID, identifier: int, revision: int, outcome: str
) -> Receipt:
    """输入历史项、版本和投标结果，返回新版本及索引任务。结果无效或处理中拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        tx = library(unit)
        item = version(tx, "history", identifier, revision, lock=True)
        if outcome not in OUTCOMES:
            raise BusinessError(Code.BAD)
        if item.status not in {"ready", "blocked"}:
            raise BusinessError(Code.JOB)
        new = replace(item, outcome=outcome, revision=revision + 1, status="indexing", job=None)
        tx.unindex(item.kind, item.id)
        return _enqueue(tx, tx.save_entry(new), request, "index")

    return change(
        db, actor, request, "更新投标结果", f"历史投标书/{identifier}", [revision, outcome], perform
    )


def remove(
    db: Database, actor: Actor, request: UUID, kind: str, identifier: int, revision: int
) -> Receipt:
    """对已二次确认的目标撤下索引及有效绑定，返回删除版本。越权、旧版时拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        tx = library(unit)
        item = version(tx, kind, identifier, revision, lock=True)
        tx.unindex(kind, identifier)
        tx.remove_entry(item)
        return {"id": identifier, "revision": revision + 1}

    label = "企业资料" if kind == "asset" else "历史投标书"
    return change(db, actor, request, "撤下资料", f"{label}/{identifier}", revision, perform)
