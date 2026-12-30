# 只消费已有资料任务，领取和发布分为短事务。解析和嵌入期间不占用数据库锁。
# 不信任查看者身份、客户端进度或过期租约，不自动重试失败和取消项。
import logging
from collections.abc import Callable
from dataclasses import replace
from uuid import uuid4

from pydantic import TypeAdapter

from apps.api.domain.certificates import MAX_PAGES, parsed_fields, warnings
from apps.api.domain.clean_blocks import clean, eligible
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Block, Entry, Library, Parsed, Vector
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Job
from apps.api.domain.workflow import Actor
from apps.api.services.access import read_object
from apps.api.services.audit import scoped
from apps.api.services.catalog import JOB_TYPES, Tools, library, today
from apps.api.services.jobs import publishable
from apps.api.services.library_lease import LeaseLost, monitor
from apps.api.services.retrieval import embed

_PARSE = TypeAdapter(Parsed)
MAX_TEXT = 2_000_000
_LOG = logging.getLogger(__name__)


def _input(tx: Library, job: Job) -> Entry:
    item = tx.job_entry(job.id, True)
    if (
        item.job != job.id
        or not job.current
        or job.kind not in JOB_TYPES
        or not job.kind.startswith(item.kind + "_")
        or owner(tx, job.id) != tx.actor
    ):
        raise BusinessError(Code.STALE)
    expected = "processing" if job.kind.endswith("_parse") else "indexing"
    if item.status != expected:
        raise BusinessError(Code.JOB)
    return item


def _claim(db: Database, actor: Actor, identifier: int) -> tuple[Entry, int] | None:
    with scoped(db, actor) as unit:
        tx = library(unit)
        job = tx.job(identifier, True)
        if job.status != "queued" or job.kind not in JOB_TYPES or not job.current:
            return None
        item = _input(tx, job)
        step = "本机解析与复核准备" if item.status == "processing" else "更新检索索引"
        tx.transition(job, "running", step, max(job.progress, 10))
        tx.log(uuid4(), "领取资料任务", f"任务/{identifier}", "成功")
        return item, job.revision + 1


def _parse(db: Database, actor: Actor, tools: Tools, item: Entry) -> Entry:
    if tools.documents is None:
        raise BusinessError(Code.OFFLINE)
    content = read_object(db, actor, tools.storage, item.file_id, item.file_revision)
    parsed = tools.documents.parse(
        content, item.mime, item.category if item.kind == "asset" else "history"
    )
    # 从原始字段重新建模，避免直接接受未经检查的 dataclass 实例。
    result = _PARSE.validate_python({"pages": parsed.pages, "fields": parsed.fields})
    count = len(result.pages)
    if not 1 <= count <= MAX_PAGES or sum(map(len, result.pages)) > MAX_TEXT:
        raise BusinessError(Code.BAD)
    if item.kind == "asset":
        fields = parsed_fields(item.category, result.fields, count)
        return replace(item, fields=fields, pages=count, status="pending_review")
    blocks = clean(result.pages, item.title, item.bid_code)
    return replace(
        item,
        pages=count,
        blocks=blocks,
        sanitized=bool(blocks),
        status="ready" if blocks else "blocked",
    )


def _index(item: Entry) -> Entry:
    if item.kind == "history":
        usable = bool(item.blocks) and item.sanitized
        return replace(item, status="ready" if usable else "blocked")
    blocks = tuple(
        Block(field.name, f"{item.title} {field.name} {field.value}", field.page)
        for field in item.fields
        if field.value
    )
    if not blocks:
        raise BusinessError(Code.BAD)
    return replace(item, blocks=blocks, status="ready")


def _publish(
    db: Database,
    actor: Actor,
    identifier: int,
    lease: int,
    original: Entry,
    result: Entry | None,
    vectors: tuple[Vector, ...],
    failure: str,
) -> None:
    with scoped(db, actor) as unit:
        tx = library(unit)
        job = tx.job(identifier, True)
        if not publishable(job, lease) or _input(tx, job) != original:
            return
        if result is None:
            tx.transition(job, "failed", failure, job.progress)
            tx.log(uuid4(), "处理资料", f"任务/{identifier}", "失败")
            return
        saved = tx.save_entry(result)
        if saved != result:
            raise BusinessError(Code.STALE)
        tx.unindex(result.kind, result.id)
        # 解析与嵌入可能跨过本地零点。发布时重判，过期仍留档并撤销旧索引。
        if eligible(result) and (
            result.kind != "asset" or warnings(result, tx.rules(), today())[0] != "expired"
        ):
            tx.index_entry(result, vectors)
        step = {
            "pending_review": "等待人工复核",
            "ready": "资料处理完成",
            "blocked": "未提取到安全片段，请核对原件。",
        }
        tx.transition(job, "succeeded", step[result.status], 100)
        tx.log(uuid4(), "处理资料", f"任务/{identifier}", "成功")


def _vectors(tools: Tools, item: Entry, check: Callable[[], None]) -> tuple[Vector, ...]:
    if not eligible(item):
        return ()
    vectors: list[Vector] = []
    for block in item.blocks:
        check()
        vectors.append(embed(tools.embedder, block.text))
    return tuple(vectors)


def _execute(db: Database, actor: Actor, tools: Tools, identifier: int) -> None:
    claimed = _claim(db, actor, identifier)
    if claimed is None:
        return
    item, lease = claimed
    failure = "本机文档解析未完成，请检查文件和解析环境后重试。"
    try:
        with monitor(db, actor, identifier, lease) as watch:
            result = _parse(db, actor, tools, item) if item.status == "processing" else _index(item)
            failure = "本机索引未完成，请检查嵌入材料后重试。"
            vectors = _vectors(tools, result, watch.check)
        failure = "资料更新未完成，请刷新后重试。"
        _publish(db, actor, identifier, lease, item, result, vectors, "")
    except LeaseLost:
        raise
    except Exception:
        _publish(db, actor, identifier, lease, item, None, (), failure)
        raise


def dispatch(db: Database, viewer: Actor, tools: Tools, identifier: int) -> None:
    """由同组织访问通知已排队任务。仅原发起人领取，无返回，失败只记录固定类别。"""
    try:
        with scoped(db, viewer) as tx:
            job = tx.job(identifier)
            if job.kind not in JOB_TYPES or job.status != "queued" or not job.current:
                return
            actor = owner(tx, identifier)
        _execute(db, actor, tools, identifier)
    except Exception:
        _LOG.warning('{"event":"library_job_incomplete"}')
