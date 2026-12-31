# 校验阶段二的组织、项目、选包、材料和规则版本，集中计算当前输入摘要。
# 只读取已授权的业务记录，不把历史快照当作本期有效证据。
import json
from dataclasses import asdict, dataclass, replace
from datetime import date
from hashlib import sha256

from apps.api.domain.clauses import ready
from apps.api.domain.clean_blocks import eligible
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry, Rules
from apps.api.domain.matches import Evidence, Matches, Matching, Material, Offer
from apps.api.domain.records import Project, Transaction
from apps.api.domain.scoring import check_material
from apps.api.domain.tenders import Tender
from apps.api.domain.workflow import Stage, States, authorize, reopen, start
from apps.api.services.access import bound_file
from apps.api.services.catalog import BUSINESS_ZONE, library, version
from apps.api.services.tender_state import snapshot

MATCH_JOB = "match_recalculate"


@dataclass(frozen=True)
class Context:
    tx: Matches
    project: Project
    tender: Tender
    rules: Rules
    old: Matching | None
    end: date | None


def port(unit: Transaction) -> Matches:
    """取同组织匹配端口，缺失时抛 OFFLINE。"""
    if not isinstance(unit, Matches):
        raise BusinessError(Code.OFFLINE)
    return unit


def _authorized_tender(tx: Matches, tender: Tender) -> None:
    if tender.status != "ready" or not tender.package or not ready(tender.clauses):
        raise BusinessError(Code.STAGE)
    if tender.package not in {p.ref for p in tender.packages if p.name.strip()}:
        raise BusinessError(Code.STAGE)
    docs = {doc.id for doc in tender.documents}
    for item in tender.clauses:
        if item.line.package not in ("", tender.package) or item.document not in docs:
            raise BusinessError(Code.DENIED)
    for doc in tender.documents:
        bound_file(tx, doc.file_id, doc.file_revision)


def load(
    unit: Transaction,
    project: int,
    revision: int | None,
    rule_version: int | None,
    *,
    lock: bool = True,
) -> Context:
    """按期望版读取项目、规则和旧记录。越权、过期、未过第一阶段或终审通过时拒绝。"""
    tx = port(unit)
    rules = library(unit).rules(lock)
    if rule_version is not None and rule_version != rules.revision:
        raise BusinessError(Code.STALE)
    current, tender = snapshot(tx, project, revision, lock=lock)
    authorize(current.states, 2)
    if current.states[-1] == Stage.CONFIRMED:
        raise BusinessError(Code.STAGE)
    _authorized_tender(tx, tender)
    old = tx.matching(project, lock)
    if old and (old.project != project or old.package != tender.package):
        raise BusinessError(Code.DENIED)
    end = current.deadline.astimezone(BUSINESS_ZONE).date() if current.deadline else None
    return Context(tx, current, tender, rules, old, end)


def evidence(ctx: Context, ref: Evidence, *, lock: bool = False) -> Entry:
    """验证材料或清洗历史的组织、版本和页。未命中或历史未清洗抛业务异常。"""
    item = version(library(ctx.tx), ref.kind, ref.id, ref.revision, lock=lock)
    if not 1 <= ref.page <= item.pages or item.status != "ready":
        raise BusinessError(Code.STALE)
    if ref.kind == "history" and (
        not eligible(item) or not any(b.page == ref.page for b in item.blocks)
    ):
        raise BusinessError(Code.DENIED)
    return item


def bindings(
    ctx: Context, materials: tuple[Material, ...], *, lock: bool = True
) -> dict[int, Entry]:
    """按绑定清单返回同组织已复核记录，拒绝旧版、重复项和不匹配用途。"""
    entries: dict[int, Entry] = {}
    for item in sorted(materials, key=lambda m: m.id):
        if item.id in entries:
            raise BusinessError(Code.BAD)
        entry = version(library(ctx.tx), "asset", item.id, item.revision, lock=lock)
        check_material(item, entry)
        entries[item.id] = entry
    return entries


def remaining(ctx: Context) -> tuple[Material, ...]:
    """从旧快照保留可复用版本，撤下的材料不再显示。数据源故障原样上抛。"""
    if not ctx.old:
        return ()
    result = []
    for item in ctx.old.materials:
        try:
            bindings(ctx, (item,), lock=False)
        except BusinessError as error:
            if error.code not in (Code.STALE, Code.DENIED):
                raise
        else:
            result.append(item)
    return tuple(result)


def snapshot_fields(fields: list[tuple[str, object]]) -> dict[str, object]:
    """剔除旧快照缺省的假值标记，保留隔离与回退的实际变更，兼容已确认的历史摘要。"""
    return {
        key: value
        for key, value in fields
        if key not in {"isolated", "fallback"} or value is not False
    }


def basis(ctx: Context, offer: Offer, materials: tuple[Material, ...]) -> str:
    """为当前包、条款、文件、截止日、配置与输入生成稳定摘要，不含本次写入推进的版本号。"""
    tender = replace(ctx.tender, revision=0, job=None)
    parts = [
        asdict(tender, dict_factory=snapshot_fields),
        str(ctx.end),
        asdict(ctx.rules),
        asdict(offer),
        [asdict(m) for m in materials],
    ]
    return sha256(json.dumps(parts, sort_keys=True, allow_nan=False).encode()).hexdigest()


def current(ctx: Context, *, lock: bool = False) -> Matching:
    """取有效结果并再查所有人工引用，无可用版本时抛 MATCH 或 STALE。"""
    old = ctx.old
    if not old or old.revision != ctx.project.revision or old.rule_version != ctx.rules.revision:
        raise BusinessError(Code.MATCH)
    if old.basis != basis(ctx, old.offer, old.materials):
        raise BusinessError(Code.STALE)
    bindings(ctx, old.materials, lock=lock)
    for decision in old.decisions:
        if decision.source:
            evidence(ctx, decision.source, lock=lock)
    return old


def active(ctx: Context, changed: bool = True) -> States:
    """按人工开始或上游变更返回本期六阶段。变更重开下游，非法阶段抛 STAGE。"""
    states = ctx.project.states
    if states[1] in (Stage.OPEN, Stage.REVIEW):
        return start(states, 2, human=True)
    if changed:
        return reopen(states, 2)
    return states


def save(ctx: Context, state: Matching, states: States) -> Matching:
    """提交新一版完整快照，核验仓储回传。版本或结果不符时抛 STALE 并回滚。"""
    if ctx.tx.save_matching(state, states) != state:
        raise BusinessError(Code.STALE)
    return state


def require_confirmed(unit: Transaction, project: Project, stage: int) -> None:
    """按同一校验器拒绝下游访问已失效的匹配。缺证抛 STAGE。"""
    if stage <= 2:
        return
    if not isinstance(unit, Matches):
        raise BusinessError(Code.STAGE)
    ctx = load(unit, project.id, project.revision, None, lock=False)
    if current(ctx).status != "confirmed":
        raise BusinessError(Code.STAGE)
