# 在成员授权后预检模板，再按同一交易版本提交完整报价与技术参数。
# 不执行表格内容，预检和假设基准价不落库，不信任前端提供的小计或汇总。
import re
from base64 import b64decode
from binascii import Error
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from apps.api.domain.eligibility import cap
from apps.api.domain.errors import BusinessError, Code, SheetError
from apps.api.domain.matches import Offer, Parameter, Price, Sheets
from apps.api.domain.pricing import MAX_ROWS, Totals, Trial, benchmark, totals, trial
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import change, scoped
from apps.api.services.match_state import Context, basis, current, load, remaining, save
from apps.api.services.matching import calculate, input_states

MAX_BYTES = 20 * 1024 * 1024
_TYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
}
_HEADERS = {"prices": ("itemName", "qty", "unitPriceWan", "role"), "parameters": ("key", "value")}


@dataclass(frozen=True)
class Preview:
    revision: int
    rule_version: int
    offer: Offer
    totals: Totals
    token: str


@dataclass(frozen=True)
class Saved:
    id: int
    revision: int
    totals: Totals


def _bytes(name: str, mime: str, encoded: str) -> bytes:
    stem, _, extension = name.rpartition(".")
    if (
        not stem.strip()
        or re.search(r"[/\\:\x00-\x1f]", name)
        or mime != _TYPES.get(extension.lower())
    ):
        raise BusinessError(Code.FORMAT)
    if len(encoded) > 4 * ((MAX_BYTES + 2) // 3):
        raise BusinessError(Code.SIZE)
    try:
        raw = b64decode(encoded, validate=True)
    except (ValueError, Error):
        raise BusinessError(Code.FORMAT) from None
    if len(raw) > MAX_BYTES:
        raise BusinessError(Code.SIZE)
    if not raw:
        raise BusinessError(Code.FORMAT)
    return raw


def merge(old: Offer, kind: str, rows: tuple[tuple[str, ...], ...]) -> Offer:
    """核验模板首行和所有数据行，替换一个输入组。失败只携带行号和列代号。"""
    if kind not in _HEADERS or type(rows) is not tuple or not rows or rows[0] != _HEADERS[kind]:
        raise SheetError(1, "header")
    if len(rows) < 2 or len(rows) > MAX_ROWS + 1:
        raise SheetError(min(len(rows) + 1, MAX_ROWS + 2), "row")
    for index, row in enumerate(rows[1:], 2):
        if (
            type(row) is not tuple
            or len(row) != len(rows[0])
            or not all(type(x) is str for x in row)
        ):
            raise SheetError(index, "row")
    if kind == "prices":
        prices = tuple(Price(r[0], r[1], r[2], r[3]) for r in rows[1:])
        updated = replace(old, rows=prices, rounding_accepted=False)
    else:
        updated = replace(old, parameters=tuple(Parameter(r[0], r[1]) for r in rows[1:]))
    totals(updated, None)
    return updated


def _token(ctx: Context, offer: Offer) -> str:
    actor = ctx.tx.actor
    inputs = basis(ctx, replace(offer, rounding_accepted=False), remaining(ctx))
    key = f"{actor.org}/{actor.uid}/{ctx.project.id}/{ctx.project.revision}/{inputs}"
    return sha256(key.encode()).hexdigest()


def preview(
    db: Database,
    actor: Actor,
    project: int,
    revision: int,
    rule_version: int,
    reader: Sheets | None,
    kind: str,
    name: str,
    mime: str,
    encoded: str,
) -> Preview:
    """按有权查看的项目版读单一模板，返回完整变更预览。源版本变化、文件无效拒绝。"""
    with scoped(db, actor) as tx:
        load(tx, project, revision, rule_version, lock=False)
    content = _bytes(name, mime, encoded)
    if reader is None:
        raise BusinessError(Code.OFFLINE)
    rows = reader.read(content, mime)
    with scoped(db, actor) as tx:
        ctx = load(tx, project, revision, rule_version, lock=False)
        offer = merge(ctx.old.offer if ctx.old else Offer(), kind, rows)
        return Preview(
            revision, rule_version, offer, totals(offer, cap(ctx.tender)), _token(ctx, offer)
        )


def submit(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    rule_version: int,
    offer: Offer,
    token: str | None,
) -> Saved:
    """按期望版本提交报价全量值，返回新版本和小计。预检失效、未确认舍入或越界则回滚。"""

    def perform(unit: Transaction) -> Receipt:
        ctx = load(unit, project, revision, rule_version)
        if token is not None and token != _token(ctx, offer):
            raise BusinessError(Code.STALE)
        view = totals(offer, cap(ctx.tender))
        if not offer.rows and not offer.parameters:
            raise SheetError(2, "row")
        if view.roundingRequired and not offer.rounding_accepted:
            raise SheetError(1, "roundingAccepted")
        updated = calculate(ctx, offer, remaining(ctx))
        save(ctx, updated, input_states(ctx, offer, updated.materials))
        limit = int(Decimal(view.limitWan) * 100) if view.limitWan else 0
        return {"id": project, "revision": updated.revision, "limit": limit}

    payload = [revision, rule_version, asdict(offer), token]
    receipt = change(db, actor, request, "确认报价与参数", f"项目/{project}", payload, perform)
    limit = format(Decimal(receipt["limit"]) / 100, ".2f") if receipt["limit"] else None
    return Saved(project, receipt["revision"], totals(offer, limit))


def estimate(
    db: Database,
    actor: Actor,
    project: int,
    revision: int,
    rule_version: int,
    base: str | None,
    bids: tuple[str, ...] | None,
) -> Trial:
    """只按本项目已保存单价试算，返回假设结果。未报价、非法输入或失效版本拒绝。"""
    if (base is None) == (bids is None):
        raise BusinessError(Code.BAD)
    with scoped(db, actor) as tx:
        ctx = load(tx, project, revision, rule_version, lock=False)
        view = totals(current(ctx).offer, cap(ctx.tender))
        return trial(view.totalWan, base if base is not None else benchmark(bids or ()))
