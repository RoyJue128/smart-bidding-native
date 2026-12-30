# 排版任务分为 DOCX 检查点与 PDF 复验。转换在锁外，保存时锁任务再查原领取版。
# 每次生成使用新私桶键，失租时不能删除既有检查点或更改新领取者的任务状态。
import logging
from dataclasses import dataclass, replace
from uuid import uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import LAYOUT_JOB as LAYOUT_JOB
from apps.api.domain.layouts import Assembly, Layout, Renderer
from apps.api.domain.library import Storage
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Job, Transaction
from apps.api.domain.verify_text import verify
from apps.api.domain.workflow import Actor
from apps.api.services import layout, layout_files
from apps.api.services.audit import scoped
from apps.api.services.jobs import publishable
from apps.api.services.library_lease import LeaseLost, LeaseWatch
from apps.api.services.uploads import PDF, WORD

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Tools:
    storage: Storage
    renderer: Renderer | None


@dataclass(frozen=True)
class Claim:
    id: int
    lease: int
    state: Layout


def _claim(db: Database, viewer: Actor, identifier: int) -> tuple[Actor, Claim] | None:
    with scoped(db, viewer) as tx:
        job = tx.job(identifier)
        if job.kind != LAYOUT_JOB or job.status != "queued" or not job.current:
            return None
        actor = owner(tx, identifier)
    with scoped(db, actor) as tx:
        if tx.job(identifier, True) != job or owner(tx, identifier) != actor:
            return None
        _, state = layout.job_input(tx, job)
        step = "从已保存文档继续转换" if state.docx else "正在核对排版材料"
        tx.transition(job, "running", step, max(job.progress, 10))
        tx.log(uuid4(), "领取排版任务", f"任务/{identifier}", "成功")
        return actor, Claim(identifier, job.revision + 1, state)


def _locked(tx: Transaction, claim: Claim) -> Job:
    job = tx.job(claim.id, True)
    if job.id != claim.id or not publishable(job, claim.lease) or owner(tx, claim.id) != tx.actor:
        raise LeaseLost()
    return job


def _check(tx: Transaction, claim: Claim) -> layout.Context:
    job = _locked(tx, claim)
    ctx, state = layout.job_input(tx, job)
    if state != claim.state:
        raise LeaseLost()
    return ctx


def persist(db: Database, actor: Actor, claim: Claim, result: Layout | None) -> None:
    """在保存事务锁定本次领取版本，等锁后再次检查。失租抛 LeaseLost，无写入。"""
    with scoped(db, actor) as tx:
        ctx = _check(tx, claim)
        job = _locked(tx, claim)
        target = f"任务/{claim.id}"
        if result is None:
            progress = max(job.progress, 50 if claim.state.docx else 10)
            tx.transition(job, "failed", "请核对原件、字体和本机转换服务后重试。", progress)
            tx.log(uuid4(), "排版复验", target, "失败")
            return
        before = claim.state
        if before.status == "processing":
            if not result.docx or result != replace(before, status="rendering", docx=result.docx):
                raise BusinessError(Code.LAYOUT)
            layout.save(ctx, result, ctx.states)
            tx.log(uuid4(), "保存排版检查点", target, "成功")
            return
        if result.status not in ("ready", "blocked") or not result.proof or not result.pdf:
            raise BusinessError(Code.LAYOUT)
        if result != replace(
            before, status=result.status, pdf=result.pdf, pages=result.pages, proof=result.proof
        ):
            raise BusinessError(Code.STALE)
        layout.save(ctx, result, ctx.states)
        passed = result.status == "ready"
        tx.transition(
            job, "succeeded", "零字差异复验通过" if passed else "排版检查未通过，请核对。", 100
        )
        tx.log(uuid4(), "排版复验", target, "成功" if passed else "未通过")


def _monitor(db: Database, actor: Actor, claim: Claim) -> LeaseWatch:
    def renew() -> None:
        with scoped(db, actor) as tx:
            layout.port(tx).renew_layout_job(claim.id, claim.lease)

    return LeaseWatch(renew)


def _input(
    db: Database, actor: Actor, claim: Claim, storage: Storage
) -> tuple[layout.Context, Assembly]:
    with scoped(db, actor) as tx:
        ctx = _check(tx, claim)
    originals = layout_files.originals(storage, actor, ctx.sources)
    with scoped(db, actor) as tx:
        _check(tx, claim)
    return ctx, Assembly(
        ctx.title, ctx.code, claim.state.package, claim.state.config, ctx.parts, originals
    )


def _write(
    db: Database, actor: Actor, claim: Claim, storage: Storage, state: Layout, content: bytes
) -> None:
    mime = WORD if state.status == "rendering" else PDF
    output = state.docx if mime == WORD else state.pdf
    if output is None:
        raise BusinessError(Code.LAYOUT)
    with scoped(db, actor) as tx:
        _check(tx, claim)
    storage.put(actor, output.key, content, mime)
    try:
        layout_files.read(storage, actor, output, mime)
        persist(db, actor, claim, state)
    except BusinessError:
        # 仅清理明确未提交的本次随机键。事务结果不明时绝不删除。
        try:
            storage.discard(actor, output.key)
        except BusinessError:
            _LOG.warning('{"event":"layout_candidate_cleanup_failed"}')
        raise


def _key(actor: Actor) -> str:
    return f"orgs/{actor.org}/{uuid4().hex}"


def _checkpoint(db: Database, actor: Actor, claim: Claim, tools: Tools) -> Claim:
    with _monitor(db, actor, claim) as watch:
        if tools.renderer is None:
            raise BusinessError(Code.OFFLINE)
        _, source = _input(db, actor, claim, tools.storage)
        watch.check()
        docx = tools.renderer.assemble(source)
        output = layout_files.artifact(_key(actor), docx, WORD)
        result = replace(claim.state, status="rendering", docx=output)
    _write(db, actor, claim, tools.storage, result, docx)
    return replace(claim, state=result)


def _render(db: Database, actor: Actor, claim: Claim, tools: Tools) -> None:
    with _monitor(db, actor, claim) as watch:
        if tools.renderer is None:
            raise BusinessError(Code.OFFLINE)
        ctx, source = _input(db, actor, claim, tools.storage)
        refs = tuple(item.ref for item in source.originals)
        docx = layout_files.read(tools.storage, actor, claim.state.docx, WORD)
        watch.check()
        pdf = tools.renderer.render(docx)
        output = layout_files.artifact(_key(actor), pdf, PDF)
        watch.check()
        actual = tools.renderer.inspect(docx, pdf)
        state = replace(claim.state, pdf=output)
        result = verify(state, ctx.parts, refs, actual, ctx.fonts)
    _write(db, actor, claim, tools.storage, result, pdf)


def dispatch(db: Database, viewer: Actor, tools: Tools, identifier: int) -> None:
    """唤醒已入队排版，以原成员身份续接。失租不发布，失败保留检查点供人工重试。"""
    try:
        acquired = _claim(db, viewer, identifier)
        if not acquired:
            return
        actor, claim = acquired
        try:
            if claim.state.status == "processing":
                claim = _checkpoint(db, actor, claim, tools)
            _render(db, actor, claim, tools)
        except LeaseLost:
            raise
        except Exception:
            persist(db, actor, claim, None)
            raise
    except Exception:
        _LOG.warning('{"event":"layout_not_published"}')
