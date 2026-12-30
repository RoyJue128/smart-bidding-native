# 将已校验的报价和参数写入同版本的不可变快照。数据库小计与明细行交叉校验。
# 不做试算、评分、限价裁决或隐式精度截断。
import re
from dataclasses import asdict, dataclass
from decimal import ROUND_HALF_UP, Decimal

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Matching, Offer, Price
from apps.api.repositories.core import Scoped

_AMOUNT = re.compile(r"\d{1,12}(?:\.\d{1,2})?", re.ASCII)
_QUANTITY = re.compile(r"\d{1,10}(?:\.\d{1,2})?", re.ASCII)
_UNIT = re.compile(r"\d{1,10}(?:\.\d{1,4})?", re.ASCII)
_CENT = Decimal("0.01")
_MAX = Decimal("999999999999.99")
_STATE = TypeAdapter(Matching)


@dataclass(frozen=True)
class Amounts:
    subtotals: tuple[Decimal, ...]
    total: Decimal
    parts: Decimal
    omitted: Decimal


def _subtotal(item: Price, accepted: bool) -> Decimal:
    if not _QUANTITY.fullmatch(item.qty) or not _UNIT.fullmatch(item.unit_price_wan):
        raise BusinessError(Code.BAD)
    if item.role not in {"item", "whole", "part"} or not item.item_name.strip():
        raise BusinessError(Code.BAD)
    quantity = Decimal(item.qty)
    product = quantity * Decimal(item.unit_price_wan)
    rounded = product.quantize(_CENT, rounding=ROUND_HALF_UP)
    if quantity <= 0 or rounded > _MAX or (rounded != product and not accepted):
        raise BusinessError(Code.BAD)
    return rounded


def amounts(offer: Offer) -> Amounts:
    """按已确认精度复核报价，返回明细、总价、配件合计及缺漏金额。未确认舍入拒绝。"""
    if not _AMOUNT.fullmatch(offer.omitted_wan) or sum(r.role == "whole" for r in offer.rows) > 1:
        raise BusinessError(Code.BAD)
    subtotals = tuple(_subtotal(r, offer.rounding_accepted) for r in offer.rows)
    parts = sum(
        (v for v, r in zip(subtotals, offer.rows, strict=True) if r.role == "part"), Decimal(0)
    )
    total = sum(subtotals, Decimal(0)) - parts
    if max(total, parts) > _MAX:
        raise BusinessError(Code.BAD)
    return Amounts(subtotals, total, parts, Decimal(offer.omitted_wan))


class Pricing(Scoped):
    def _previous_match(self, project: int) -> Matching | None:
        row = self.conn.execute(
            """select details from private.match_snapshots where org_id=%s and project_id=%s
               order by revision desc,id desc limit 1""",
            (self.actor.org, project),
        ).fetchone()
        return _STATE.validate_python(row[0]) if row else None

    def _store_match(self, state: Matching, tender_id: int, values: Amounts) -> int:
        # 业务任务重算与人工确认有各自版本；上一轮成功任务不充当新人工操作的任务。
        row = self.conn.execute(
            """insert into private.match_snapshots(org_id,project_id,revision,tender_snapshot_id,
            package_ref,rule_version,basis,status,job_id,actor_id,total_wan,parts_wan,omitted_wan,
            rounding_accepted,details) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            returning id""",
            (
                self.actor.org,
                state.project,
                state.revision,
                tender_id,
                state.package,
                state.rule_version,
                state.basis,
                state.status,
                state.job,
                self.actor.uid,
                values.total,
                values.parts,
                values.omitted,
                state.offer.rounding_accepted,
                Jsonb(asdict(state)),
            ),
        ).fetchone()
        if not row or type(row[0]) is not int:
            raise BusinessError(Code.STALE)
        return row[0]

    def _store_prices(self, state: Matching, snapshot: int, values: Amounts) -> None:
        rows = [
            (
                self.actor.org,
                state.project,
                state.revision,
                snapshot,
                index,
                item.item_name,
                Decimal(item.qty),
                Decimal(item.unit_price_wan),
                values.subtotals[index - 1],
                item.role,
            )
            for index, item in enumerate(state.offer.rows, 1)
        ]
        if rows:
            with self.conn.cursor() as cursor:
                cursor.executemany(
                    """insert into public.bid_pricing_items(org_id,project_id,revision,snapshot_id,
                    line_no,item_name,qty,unit_price_wan,subtotal_wan,role)
                    values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    rows,
                )
