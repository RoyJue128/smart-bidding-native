# 终审准入、输入绑定及持久化回读。先授权后取数，不将任务或项目号当成证明。
# 定稿后只凭不可变快照及当时的证明取件，历史库的后续操作不能改写成品。
from dataclasses import dataclass, replace
from uuid import UUID

from apps.api.domain.assembly import required_fonts
from apps.api.domain.consistency import Inputs, scan
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Layout
from apps.api.domain.records import Job, Project, Transaction
from apps.api.domain.review import EXPORT, SCAN, Report, Reviews
from apps.api.domain.verify_text import attested, digest
from apps.api.domain.waivers import allowed, archived_file
from apps.api.domain.workflow import Stage, States, authorize, check_object
from apps.api.services import layout
from apps.api.services.catalog import BUSINESS_ZONE, library


@dataclass(frozen=True)
class Context:
    unit: Reviews
    frozen: layout.Context
    data: Inputs
    initial: Report
    old: Report | None


def port(tx: Transaction) -> Reviews:
    """取同组织终审事务，缺少端口抛 OFFLINE。"""
    if not isinstance(tx, Reviews):
        raise BusinessError(Code.OFFLINE)
    return tx


def _inputs(unit: Reviews, project: Project, ctx: layout.Context) -> Inputs:
    tender = unit.tender(project.id)
    matched = unit.matching(project.id)
    if not tender or not matched or matched.status != "confirmed":
        raise BusinessError(Code.STAGE)
    for item in (tender, matched):
        if (item.project, item.revision, item.package) != (
            project.id,
            project.revision,
            ctx.book.package,
        ):
            raise BusinessError(Code.STALE)
    end = project.deadline.astimezone(BUSINESS_ZONE).date() if project.deadline else None
    local = [
        entry
        for entry in library(unit).entries("history")
        if entry.source == "local_upload"
        and entry.kind == "history"
        and entry.project != project.id
    ]
    titles = {entry.title for entry in local if entry.status == "ready" and entry.sanitized}
    names = tuple(sorted(titles.union(unit.legacy_entities(project.id))))
    incomplete = bool(local)
    return Inputs(project.title, end, tender, matched, ctx.parts, names, incomplete)


def load(tx: Transaction, project: int, revision: int | None, *, lock: bool = True) -> Context:
    """核对前五阶段、授权标包、有效证据及排版，返回输入与旧报告。失效拒绝。"""
    unit = port(tx)
    current = tx.project(project)
    authorize(current.states, 6)
    if current.states[-1] == Stage.CONFIRMED:
        raise BusinessError(Code.STAGE)
    ctx = layout.load(tx, project, revision, lock=lock)
    authorize(ctx.states, 6)
    state = layout.checked(ctx)
    if state.status != "confirmed" or not state.proof:
        raise BusinessError(Code.LAYOUT)
    data = _inputs(unit, unit.project(project), ctx)
    proof = state.proof.digest
    basis = digest([ctx.basis, proof, str(data.opening), data.legacy, data.incomplete])
    initial = Report(project, state.revision, state.package, proof, basis)
    old = unit.review(project, lock)
    if old and old.project != project:
        raise BusinessError(Code.DENIED)
    return Context(unit, ctx, data, initial, old)


def current(ctx: Context) -> Report | None:
    """读取同一有效输入上的报告，首次或过期返回空。"""
    old = ctx.old
    if not old or ctx.frozen.states[-1] != Stage.ACTIVE:
        return None
    match = (old.revision, old.proof, old.package, old.basis)
    new = ctx.initial
    return old if match == (new.revision, new.proof, new.package, new.basis) else None


def validated(ctx: Context) -> Report:
    """在处置及导出边界重算五检，提示不参与比较。缺失、串版或漏项拒绝。"""
    old = current(ctx)
    if not old or not old.review or not old.brief or old.status not in ("ready", "exporting"):
        raise BusinessError(Code.REVIEW)
    if tuple(replace(i, hint="") for i in old.issues) != scan(ctx.data):
        raise BusinessError(Code.REVIEW)
    return old


def job_input(tx: Transaction, job: Job) -> tuple[Context, Report]:
    """校验当前排队或运行的原任务输入，返回冻结上下文和报告。旧输入抛 STALE。"""
    if not job.current or not job.project or job.kind not in (SCAN, EXPORT):
        raise BusinessError(Code.JOB)
    ctx = load(tx, job.project, None)
    state = current(ctx)
    if not state or state.job != job.id or tx.job(job.id, True) != job:
        raise BusinessError(Code.STALE)
    if job.kind == SCAN:
        if state != replace(ctx.initial, job=job.id, review=job.id):
            raise BusinessError(Code.REVIEW)
    elif validated(ctx).status != "exporting" or not allowed(replace(state, status="ready")):
        raise BusinessError(Code.REVIEW)
    return ctx, state


def save(ctx: Context, state: Report, states: States, request: UUID | None = None) -> Report:
    """同一事务核对生成的任务号、快照号及真实状态。偏差回滚，抛 STALE。"""
    unit = ctx.unit
    saved = unit.save_review(state, states, request)
    expected = state
    if request:
        expected = replace(state, job=saved.job, review=state.review or saved.job)
    if state.status == "published":
        if not saved.snapshot:
            raise BusinessError(Code.EXPORT)
        expected = replace(state, snapshot=saved.snapshot)
    if not saved.job or not saved.review or saved != expected:
        raise BusinessError(Code.STALE)
    project = unit.project(state.project)
    if project.states != states or project.revision != state.revision + int(bool(saved.snapshot)):
        raise BusinessError(Code.STALE)
    # 正式快照要等任务成功并写入同事务审计后才能读回，由 persist 完成终检。
    if saved.status != "published" and unit.review(state.project) != saved:
        raise BusinessError(Code.STALE)
    return saved


def published(tx: Transaction, project: Project) -> Report:
    """核对当前项目与正式快照、入版证明和完整格式清单。越权或失效时拒绝交付。"""
    authorize(project.states, 6)
    if project.states[5] != Stage.CONFIRMED or project.status == "abandoned":
        raise BusinessError(Code.EXPORT)
    unit = port(tx)
    state = unit.review(project.id)
    if not state or not state.snapshot or state.project != project.id:
        raise BusinessError(Code.EXPORT)
    if project.revision != state.revision + 1 + int(project.status == "archived"):
        raise BusinessError(Code.STALE)
    archived_file(state, state.snapshot)
    tender = unit.tender(project.id)
    proof = unit.layout(project.id)
    if not tender or not proof or not proof.proof or proof.status != "confirmed":
        raise BusinessError(Code.EXPORT)
    for item in (proof, tender):
        if (item.project, item.package, item.revision) != (
            project.id,
            state.package,
            state.revision,
        ):
            raise BusinessError(Code.STALE)
    if (
        proof.proof.digest != state.proof
        or proof.proof.failures
        or not attested(proof, required_fonts(tender))
    ):
        raise BusinessError(Code.LAYOUT)
    if not allowed(replace(state, status="ready")):
        raise BusinessError(Code.EXPORT)
    _distinct(tx, state, proof)
    return state


def _distinct(tx: Transaction, state: Report, proof: Layout) -> None:
    for file in state.files:
        check_object(tx.actor, tx.actor.org, file.artifact.key)
        if any(
            a and (a.key == file.artifact.key or a.digest == file.artifact.digest)
            for a in (proof.docx, proof.pdf)
        ):
            raise BusinessError(Code.EXPORT)
