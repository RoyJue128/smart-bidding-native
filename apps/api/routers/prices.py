# 绑定同一项目、规则版本下的导入预检、整批提交和假设报价试算。
# 输入金额均为万元十进制字符串，不接受外部小计、总价或评分。
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter
from pydantic import Field, StrictBool

from apps.api.routers.assets import Confirmation, File
from apps.api.routers.context import Body, Identifier, Write
from apps.api.routers.matches import Version
from apps.api.routers.tenders import Ctx
from apps.api.services import imports, match_views
from apps.api.services import match_types as types

router = APIRouter(prefix="/api/projects/{identifier}")


class Import(Write):
    ruleVersion: Version
    kind: Literal["prices", "parameters"]
    file: File


class PriceRow(Body):
    itemName: str
    qty: str
    unitPriceWan: str
    role: Literal["whole", "item", "part"] = "item"


class Technical(Body):
    key: str
    value: str


class Prices(Confirmation):
    ruleVersion: Version
    rows: list[PriceRow]
    parameters: list[Technical]
    omittedWan: str = "0.00"
    roundingAccepted: StrictBool = False
    previewHash: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")


class Simulation(Write):
    ruleVersion: Version
    benchmarkWan: str | None = None
    validBidsWan: list[str] | None = None


@dataclass(frozen=True)
class Checked:
    revision: int
    ruleVersion: int
    offer: match_views.OfferView
    totals: types.Totals
    previewHash: str


@router.post("/price-imports")
def preview(identifier: Identifier, form: Import, ctx: Ctx) -> Checked:
    """预检不超过 20 MiB 的 CSV、XLS 或 XLSX，返回变更和摘要，错误行不写入。"""
    file = form.file
    view = imports.preview(
        ctx.db,
        ctx.actor,
        identifier,
        form.revision,
        form.ruleVersion,
        ctx.matching.sheets,
        form.kind,
        file.name,
        file.mime,
        file.contentBase64,
    )
    return Checked(
        view.revision,
        view.rule_version,
        match_views.offer_view(view.offer),
        view.totals,
        view.token,
    )


@router.put("/prices")
def save(identifier: Identifier, form: Prices, ctx: Ctx) -> imports.Saved:
    """确认网页编辑或导入的报价和参数，返回新项目版和万元汇总。旧预览或未确认舍入拒绝。"""
    rows = tuple(
        types.Price(row.itemName, row.qty, row.unitPriceWan, row.role) for row in form.rows
    )
    params = tuple(types.Parameter(row.key, row.value) for row in form.parameters)
    offer = types.Offer(rows, params, form.omittedWan, form.roundingAccepted)
    return imports.submit(
        ctx.db,
        ctx.actor,
        identifier,
        form.requestId,
        form.revision,
        form.ruleVersion,
        offer,
        form.previewHash,
    )


@router.post("/price-trials")
def estimate(identifier: Identifier, form: Simulation, ctx: Ctx) -> types.Trial:
    """用假设基准价或有效报价数组试算当前总价，返回偏差百分数和得分。零基准或混用拒绝。"""
    bids = tuple(form.validBidsWan) if form.validBidsWan is not None else None
    return imports.estimate(
        ctx.db, ctx.actor, identifier, form.revision, form.ruleVersion, form.benchmarkWan, bids
    )
