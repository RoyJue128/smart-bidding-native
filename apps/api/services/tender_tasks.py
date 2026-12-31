# 原发起人按版本领取持久任务，解析、分章和候选生成均在事务外完成。
# 发布前回收续租线程，再锁定任务和项目，核对全部输入。只记录本机业务审计。
import logging
from dataclasses import dataclass, replace
from hashlib import sha256
from uuid import uuid4

from apps.api.domain.changes import diff
from apps.api.domain.clauses import merge, scan
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Project, Transaction
from apps.api.domain.tender_input import choose, validated
from apps.api.domain.tenders import Clause, Document, Line, Split, Tender
from apps.api.domain.workflow import Actor, Stage, States
from apps.api.services.access import bound_file, read_object
from apps.api.services.addenda import finalize
from apps.api.services.audit import scoped
from apps.api.services.catalog import library
from apps.api.services.jobs import publishable
from apps.api.services.library_lease import LeaseLost, LeaseWatch
from apps.api.services.outbound import Run, Scope, completed, failure_message
from apps.api.services.screening import bind
from apps.api.services.skill_calls import Chapters
from apps.api.services.skills import classify
from apps.api.services.tender_state import TASKS, Inputs, job_input, port, save_result

_LOG = logging.getLogger(__name__)

_STEPS = {"choose_package": "等待选包", "ready": "招标解读待复核", "review_delta": "补遗范围待核对"}


@dataclass(frozen=True)
class Claim:
    identifier: int
    lease: int
    project: Project
    state: Tender
    stars: tuple[str, ...]


def _claim(db: Database, actor: Actor, identifier: int) -> Claim | None:
    with scoped(db, actor) as unit:
        tx = port(unit)
        job = tx.job(identifier, True)
        if job.status != "queued" or job.kind not in TASKS or not job.current:
            return None
        project, state = job_input(tx, job)
        if owner(tx, identifier) != actor:
            raise BusinessError(Code.DENIED)
        stars = library(unit).rules().star_symbols
        tx.transition(job, "running", "本机解析招标文件", max(job.progress, 10))
        tx.log(uuid4(), "领取招标任务", f"任务/{identifier}", "成功")
        return Claim(identifier, job.revision + 1, project, state, stars)


def _monitor(db: Database, actor: Actor, claim: Claim) -> LeaseWatch:
    def renew() -> None:
        with scoped(db, actor) as unit:
            port(unit).renew_tender_job(claim.identifier, claim.lease)

    return LeaseWatch(renew)


def _split(db: Database, actor: Actor, inputs: Inputs, document: Document) -> Split:
    if inputs.splitter is None:
        raise BusinessError(Code.OFFLINE)
    content = read_object(db, actor, inputs.storage, document.file_id, document.file_revision)
    if sha256(content).hexdigest() != document.digest:
        raise BusinessError(Code.STALE)
    parsed = inputs.splitter.split(content, document.mime)
    return validated(parsed)


def _scope(state: Tender, split: Split) -> tuple[Line, ...]:
    if state.status == "decomposing":
        if state.packages != split.packages or split.pages != state.documents[0].pages:
            raise BusinessError(Code.STALE)
        return choose(split, state.package)
    # 补遗可能不含原文件的分包清单。仅无分包的补遗整本可作公共内容。
    if split.packages[0].ref == "all" and state.package != "all":
        return tuple(replace(line, package="") for line in split.lines)
    return tuple(line for line in split.lines if line.package in ("", state.package))


def _route(db: Database, actor: Actor, inputs: Inputs, claim: Claim) -> tuple[Inputs, Run | None]:
    if claim.state.status == "scanning" or inputs.online is None:
        return inputs, None
    doc = claim.state.documents[-1]

    def verify(tx: Transaction) -> None:
        if job_input(port(tx), tx.job(claim.identifier, True)) != (claim.project, claim.state):
            raise BusinessError(Code.STALE)
        if library(tx).rules(True).star_symbols != claim.stars:
            raise BusinessError(Code.STALE)
        bound_file(tx, doc.file_id, doc.file_revision)

    scope = Scope(
        db,
        actor,
        claim.project.id,
        claim.project.revision,
        1,
        verify,
        claim.identifier,
        claim.lease,
        doc.id,
    )
    run = Run.start(scope, inputs.online)
    if run.online is not None and inputs.screening is None:
        raise BusinessError(Code.OFFLINE)
    if run.online and inputs.extractor:
        inputs = replace(inputs, extractor=Chapters(run, inputs.extractor))
    return inputs, run


def _clauses(claim: Claim, inputs: Inputs, split: Split) -> tuple[Clause, ...]:
    state = claim.state
    # 整份授权原件先按原序识别跨章范围。分类、名称上下文与硬扫只使用本包和公共段。
    excluded = inputs.screening.blocked(split.lines) if inputs.screening else frozenset()
    lines = _scope(state, split)
    scanned = scan(state.documents[-1].id, lines, claim.stars)
    safe = tuple(line for line in lines if line.ref not in excluded)
    extractor = inputs.extractor
    if isinstance(extractor, Chapters):
        run, _ = bind(extractor.run, inputs.screening, claim.project, state, lines)
        extractor = replace(extractor, run=run)
    candidates = classify(extractor, safe)
    fallback = extractor.run.fallback_refs if isinstance(extractor, Chapters) else set()
    proposed = extractor.suggested if isinstance(extractor, Chapters) else set()
    result = []
    for row in merge(scanned, candidates):
        if row.line.ref in excluded:
            row = replace(
                row, isolated=True, confidence=None, risk="red" if row.critical else "amber"
            )
        elif row.line.ref in fallback:
            row = replace(
                row,
                fallback=True,
                source="rule",
                confidence=None,
                risk="red" if row.critical or row.star else "amber",
            )
        elif row.line.ref in proposed and not row.critical:
            row = replace(row, source="ai")
        result.append(row)
    return tuple(result)


def _process(claim: Claim, inputs: Inputs, split: Split) -> tuple[Tender, States]:
    state = claim.state
    doc = state.documents[-1]
    states = claim.project.states
    if state.status == "scanning":
        if (
            len(state.documents) != 1
            or doc.kind != "primary_tender"
            or any(s != Stage.LOCKED for s in states)
        ):
            raise BusinessError(Code.STAGE)
        checkpoint = replace(
            state,
            documents=(replace(doc, pages=split.pages),),
            packages=split.packages,
            status="choose_package",
        )
        return checkpoint, states
    if not state.package or inputs.extractor is None:
        raise BusinessError(Code.OFFLINE)
    clauses = _clauses(claim, inputs, split)
    if state.status == "decomposing":
        if not clauses or len(state.documents) != 1 or doc.kind != "primary_tender":
            raise BusinessError(Code.TENDER)
        if any(s != Stage.LOCKED for s in states):
            raise BusinessError(Code.STAGE)
        return replace(state, status="ready", clauses=clauses), (Stage.OPEN, *states[1:])
    if state.status != "updating" or doc.kind != "addendum":
        raise BusinessError(Code.STALE)
    docs = (*state.documents[:-1], replace(doc, pages=split.pages))
    return finalize(replace(state, documents=docs), states, diff(state.clauses, clauses))


def _publish(
    db: Database,
    actor: Actor,
    claim: Claim,
    result: tuple[Tender, States] | None,
    run: Run | None = None,
    failure: str = "",
) -> None:
    with scoped(db, actor) as unit:
        if run:
            run.check_mode(unit)
        tx = port(unit)
        job = tx.job(claim.identifier, True)
        if not publishable(job, claim.lease) or job_input(tx, job) != (claim.project, claim.state):
            return
        if owner(tx, job.id) != actor:
            raise BusinessError(Code.DENIED)
        if result is None:
            tx.transition(
                job,
                "failed",
                failure or "本机拆解未完成，请核对文件及解析环境后重试。",
                job.progress,
            )
            tx.log(uuid4(), "本机拆解", f"任务/{job.id}", "失败")
            return
        state, states = result
        if library(unit).rules(True).star_symbols != claim.stars:
            raise BusinessError(Code.STALE)
        save_result(tx, claim.project, claim.state, state, states)
        step = _STEPS[state.status]
        if any(row.isolated and not row.confirmed for row in state.clauses) or any(
            d.after and d.after.isolated for d in state.changes
        ):
            step += "，含仅本机处理的条款，请逐条人工复核。"
        tx.transition(job, "succeeded", completed(step, run), 100)
        tx.log(uuid4(), "本机拆解", f"任务/{job.id}", "成功")


def _execute(db: Database, actor: Actor, inputs: Inputs, identifier: int) -> None:
    claim = _claim(db, actor, identifier)
    if claim is None:
        return
    try:
        with _monitor(db, actor, claim) as watch:
            inputs, run = _route(db, actor, inputs, claim)
            split = _split(db, actor, inputs, claim.state.documents[-1])
            watch.check()
            result = _process(claim, inputs, split)
        _publish(db, actor, claim, result, run)
    except LeaseLost:
        raise
    except Exception as error:
        _publish(db, actor, claim, None, failure=failure_message(error))
        raise


def dispatch(db: Database, viewer: Actor, inputs: Inputs, identifier: int) -> None:
    """从已授权查看者定位排队任务，以原成员执行。失租不发布，故障仅写脱敏事件。"""
    try:
        with scoped(db, viewer) as tx:
            job = tx.job(identifier)
            if job.kind not in TASKS or job.status != "queued" or not job.current:
                return
            actor = owner(tx, identifier)
        _execute(db, actor, inputs, identifier)
    except Exception:
        _LOG.warning('{"event":"tender_job_incomplete"}')
