# 编排新建、补传、单包选择、补遗入库和阶段一确认；所有变更共用请求回执。
# 文件仅流入组织私桶。后台任务由独立调度器领取，不在事务中解析文档。
import logging
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID, uuid4

from apps.api.domain.changes import can_upload
from apps.api.domain.clauses import ready, review
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Storage
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.tender_input import amount
from apps.api.domain.tenders import Tender, Tenders
from apps.api.domain.workflow import Actor, Stage, States, advance, authorize, reopen, start
from apps.api.services.audit import change
from apps.api.services.tender_state import enqueue, port, save_result, snapshot

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Upload:
    mime: str
    title: str = "未命名项目"
    deadline: datetime | None = None
    code: str = ""
    limit: str | None = None


def _before(
    tx: Tenders, project: int, revision: int, digest: str, addendum: bool
) -> tuple[Tender, States] | Receipt:
    current, state = snapshot(tx, project, None)
    if addendum:
        duplicate = tx.tender_receipt(project, digest)
        if duplicate is not None:
            return duplicate
        if state.status != "ready" or not can_upload(current.deadline, datetime.now(UTC)):
            raise BusinessError(Code.TENDER)
    elif state.status != "empty" or any(stage != Stage.LOCKED for stage in current.states):
        raise BusinessError(Code.TENDER)
    if current.revision != revision:
        raise BusinessError(Code.STALE)
    return replace(state, revision=revision + 1), current.states


def _attach(
    tx: Tenders,
    state: Tender,
    states: States,
    request: UUID,
    upload: Upload,
    digest: str,
    key: str,
    addendum: bool,
) -> Receipt:
    kind = "addendum" if addendum else "primary_tender"
    doc = tx.attach_tender(state.project, kind, upload.mime, digest, key)
    if (
        doc.kind != kind
        or doc.digest != digest
        or doc.mime != upload.mime
        or doc.id <= 0
        or doc.file_id <= 0
    ):
        raise BusinessError(Code.STALE)
    updated = replace(state, documents=(*state.documents, doc), job=None)
    if addendum:
        return enqueue(tx, replace(updated, status="updating"), states, request, "tender_addendum")
    updated = replace(
        updated, status="scanning", tender_code=upload.code, max_bid_limit_wan=amount(upload.limit)
    )
    return enqueue(tx, updated, states, request, "tender_scan")


def _new(tx: Tenders, upload: Upload, revision: int, addendum: bool) -> tuple[Tender, States]:
    if revision or addendum:
        raise BusinessError(Code.BAD)
    identifier = tx.new_project(upload.title, upload.deadline)
    current, state = snapshot(tx, identifier, 1)
    return state, current.states


def upload_file(
    db: Database,
    actor: Actor,
    storage: Storage,
    request: UUID,
    revision: int,
    upload: Upload,
    content: bytes,
    project: int | None = None,
    *,
    addendum: bool = False,
) -> Receipt:
    """接收已校验原件或补遗，返回任务回执。操作过期、越权、格式不符时抛业务异常。"""
    digest = sha256(content).hexdigest()
    key = f"orgs/{actor.org}/{uuid4().hex}"
    payload = [
        revision,
        digest,
        asdict(upload) | {"deadline": upload.deadline and upload.deadline.isoformat()},
    ]
    written = False
    bound = False

    def perform(unit: Transaction) -> Receipt:
        nonlocal written, bound
        tx = port(unit)
        if project is None:
            state, states = _new(tx, upload, revision, addendum)
        else:
            prepared = _before(tx, project, revision, digest, addendum)
            if isinstance(prepared, dict):
                return prepared
            state, states = prepared
        storage.put(actor, key, content, upload.mime)
        written = True
        receipt = _attach(tx, state, states, request, upload, digest, key, addendum)
        bound = True
        return receipt

    target = f"项目/{project}" if project else "项目/"
    action = "导入补遗" if addendum else "上传招标文件"
    try:
        return change(db, actor, request, action, target, payload, perform)
    except Exception:
        if written and not bound:
            _discard(storage, actor, key)
        raise


def _discard(storage: Storage, actor: Actor, key: str) -> None:
    try:
        storage.discard(actor, key)
    except Exception:
        _LOG.error('{"event":"unbound_tender_cleanup_failed"}')


def select(
    db: Database, actor: Actor, project: int, request: UUID, revision: int, package: str
) -> Receipt:
    """人工选定一个已解析的包，返回拆解任务。无原件、未知包或重复选包抛 TENDER。"""

    def perform(unit: Transaction) -> Receipt:
        tx = port(unit)
        current, state = snapshot(tx, project, revision)
        if state.status != "choose_package" or package not in {p.ref for p in state.packages}:
            raise BusinessError(Code.TENDER)
        selected = replace(
            state, revision=revision + 1, package=package, status="decomposing", job=None
        )
        return enqueue(tx, selected, current.states, request, "tender_package")

    return change(db, actor, request, "选择标包", f"项目/{project}", [revision, package], perform)


def _active(states: States, revised: bool) -> States:
    if states[0] == Stage.OPEN:
        return start(states, 1, human=True)
    if revised:
        return reopen(states, 1)
    if states[0] != Stage.ACTIVE:
        raise BusinessError(Code.STAGE)
    return states


def confirm(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    mode: str,
    items: tuple[str, ...],
    edits: dict[str, str],
) -> Receipt:
    """按用户的逐条、批量或撤回操作更新确认记录，返回接受与跳过数量。非法编辑拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        tx = port(unit)
        current, state = snapshot(tx, project, revision)
        authorize(current.states, 1)
        if state.status != "ready":
            raise BusinessError(Code.TENDER)
        clauses, accepted = review(state.clauses, mode, items, edits)
        updated = revision
        if accepted:
            states = _active(current.states, bool(edits) or mode == "revoke")
            updated += 1
            result = replace(state, revision=updated, clauses=clauses)
            save_result(tx, current, state, result, states)
            for identifier in accepted:
                tx.record_review(project, updated, request, identifier, "edit" if edits else mode)
        return {
            "id": project,
            "revision": updated,
            "accepted": len(accepted),
            "skipped": len(items) - len(accepted),
        }

    return change(
        db, actor, request, "复核条款", f"项目/{project}", [revision, mode, items, edits], perform
    )


def finish(
    db: Database, actor: Actor, project: int, request: UUID, revision: int, number: int
) -> Receipt:
    """以明确人工动作完成招标解读，返回下一阶段。未复核关键项、未定位或越级均拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        tx = port(unit)
        current, state = snapshot(tx, project, revision)
        if number != 1:
            raise BusinessError(Code.STAGE)
        authorize(current.states, 1)
        if state.status != "ready" or not ready(state.clauses):
            raise BusinessError(Code.TENDER)
        states = advance(_active(current.states, False), 1, human=True, ready=True)
        tx.save_tender(replace(state, revision=revision + 1), states)
        tx.record_review(project, revision + 1, request, "", "stage")
        return {"id": project, "revision": revision + 1, "stage": 2}

    return change(
        db, actor, request, "确认招标解读", f"项目/{project}", [revision, number], perform
    )
