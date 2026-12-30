# 仅获取已正式发布的不可变快照。归档复制独立随机对象，不借用水印草稿。
# 归档事务只创建一次历史条目与解析任务，撤下历史不会使成品失效。
import logging
from dataclasses import dataclass, replace
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Storage
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.review import Archive, Publication
from apps.api.domain.waivers import archived_file
from apps.api.domain.workflow import Actor
from apps.api.services import review_files, review_state
from apps.api.services.audit import change, scoped
from apps.api.services.catalog import library

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Archived:
    id: int
    revision: int
    mode: str
    snapshot: int | None
    history: int | None
    job: int | None


def _selected(tx: Transaction, project: int, snapshot: int, fmt: str) -> Publication:
    state = review_state.published(tx, tx.project(project))
    if snapshot != state.snapshot or fmt not in state.formats:
        raise BusinessError(Code.EXPORT)
    return state.files[state.formats.index(fmt)]


def download(
    db: Database, actor: Actor, storage: Storage, project: int, snapshot: int, fmt: str
) -> bytes:
    """仅返回本组织当前定稿中选定的格式。读取前后验证快照，损坏或换版拒绝。"""
    request = uuid4()
    target = f"项目/{project}"
    try:
        with scoped(db, actor) as tx:
            selected = _selected(tx, project, snapshot, fmt)
        data = review_files.read(storage, actor, selected)
        with scoped(db, actor) as tx:
            if _selected(tx, project, snapshot, fmt) != selected:
                raise BusinessError(Code.EXPORT)
            tx.log(request, "下载正式成品", target, "成功")
        return data
    except BusinessError as exc:
        if exc.code not in (Code.SESSION, Code.OFFLINE):
            safe = "项目" if exc.code == Code.DENIED else target
            with scoped(db, actor) as tx:
                tx.log(request, "下载正式成品", safe, "已拒绝")
        raise


def _check(
    tx: Transaction, project: int, revision: int, mode: str, snapshot: int | None, *, lock: bool
) -> Publication | None:
    item = tx.project(project, lock)
    if item.revision != revision or item.status not in ("drafting", "review"):
        raise BusinessError(Code.STALE)
    if mode == "submitted" and snapshot:
        return archived_file(review_state.published(tx, item), snapshot)
    if mode != "abandoned" or snapshot is not None:
        raise BusinessError(Code.BAD)
    return None


def _receipt(tx: Transaction, saved: Archive, copy: Publication | None) -> Receipt:
    result = {"id": saved.project, "revision": saved.revision}
    item = tx.project(saved.project)
    if item.revision != saved.revision:
        raise BusinessError(Code.STALE)
    if not copy:
        if item.status != "abandoned" or saved.history or saved.job or saved.snapshot:
            raise BusinessError(Code.EXPORT)
        return result
    if not saved.snapshot or not saved.history or not saved.job or item.status != "archived":
        raise BusinessError(Code.EXPORT)
    job = tx.job(saved.job, True)
    if (job.kind, job.status, job.current) != ("history_parse", "queued", True) or owner(
        tx, job.id
    ) != tx.actor:
        raise BusinessError(Code.JOB)
    entry = library(tx).job_entry(job.id, True)
    if (entry.kind, entry.id, entry.source, entry.project, entry.outcome, entry.job) != (
        "history",
        saved.history,
        "system_archive",
        item.id,
        "submitted",
        job.id,
    ):
        raise BusinessError(Code.EXPORT)
    result.update(snapshot=saved.snapshot, history=saved.history, job=saved.job)
    return result


@dataclass
class _Transfer:
    actor: Actor
    storage: Storage
    project: int
    revision: int
    mode: str
    snapshot: int | None
    request: UUID
    original: Publication | None = None
    raw: bytes = b""
    created: Publication | None = None
    saving: bool = False

    def perform(self, tx: Transaction) -> Receipt:
        """在请求锁与项目锁内写入唯一独立副本。仓储回执不一致时整笔回滚。"""
        if self.original != _check(
            tx, self.project, self.revision, self.mode, self.snapshot, lock=True
        ):
            raise BusinessError(Code.EXPORT)
        if self.original:
            key = f"orgs/{self.actor.org}/{uuid4().hex}"
            self.storage.put(self.actor, key, self.raw, review_files.MIMES[self.original.format])
            self.created = Publication(
                self.original.format, replace(self.original.artifact, key=key)
            )
            review_files.read(self.storage, self.actor, self.created)
        saved = review_state.port(tx).archive_project(
            self.project, self.revision, self.mode, self.snapshot, self.created, self.request
        )
        if (saved.project, saved.revision, saved.mode, saved.snapshot) != (
            self.project,
            self.revision + 1,
            self.mode,
            self.snapshot,
        ):
            raise BusinessError(Code.EXPORT)
        result = _receipt(tx, saved, self.created)
        self.saving = True
        return result


def archive(
    db: Database,
    actor: Actor,
    storage: Storage,
    project: int,
    request: UUID,
    revision: int,
    mode: str,
    snapshot: int | None,
    confirmed: bool,
) -> Archived:
    """明确已投或中止才推进版本。按请求及项目串行防重，复制或事务失败不影响原件。"""
    copy = _Transfer(actor, storage, project, revision, mode, snapshot, request)

    def prepare() -> None:
        if confirmed is not True:
            raise BusinessError(Code.BAD)
        with scoped(db, actor) as tx:
            copy.original = _check(tx, project, revision, mode, snapshot, lock=False)
        if copy.original:
            copy.raw = review_files.read(storage, actor, copy.original)

    try:
        action = "确认已投归档" if mode == "submitted" else "中止项目"
        row = change(
            db,
            actor,
            request,
            action,
            f"项目/{project}",
            [mode, revision, snapshot, confirmed],
            copy.perform,
            prepare=prepare,
        )
    except Exception:
        # 无法确认提交结果时保留副本。复核或清理失败都不能替换原归档异常。
        try:
            if copy.created and (not copy.saving or _uncommitted(db, copy)):
                storage.discard(actor, copy.created.artifact.key)
        except BusinessError:
            _LOG.warning('{"event":"archive_copy_cleanup_failed"}')
        raise
    return Archived(
        project, row["revision"], mode, row.get("snapshot"), row.get("history"), row.get("job")
    )


def _uncommitted(db: Database, copy: _Transfer) -> bool:
    # 回执或提交故障时，以同一项目锁和原版本确认未提交。已归档或结果不明均不能删。
    with scoped(db, copy.actor) as tx:
        state = tx.project(copy.project, True)
        return state.revision == copy.revision and state.status in ("drafting", "review")
