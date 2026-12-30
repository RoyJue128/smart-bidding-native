# 同源阶段二入口。只接收成员明确提交的策略、证据引用和版本。
# 不接收外部判定、任务进度或组织参数。
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks
from pydantic import Field, StrictBool

from apps.api.routers.assets import Confirmation, Revision
from apps.api.routers.context import Body, Identifier, Write
from apps.api.routers.tenders import Ctx
from apps.api.services import decisions, match_tasks, match_views, matching
from apps.api.services import match_types as types
from apps.api.services.access import BusinessError, Code, Receipt

router = APIRouter(prefix="/api/projects/{identifier}")
Positive = Annotated[int, Field(strict=True, ge=1, le=9007199254740991)]
Version = Annotated[int, Field(strict=True, ge=0, le=9007199254740991)]


class MaterialInput(Body):
    id: Positive
    revision: Positive
    purpose: Literal[
        "contract",
        "certificate",
        "catalog",
        "screenshot",
        "commitment",
        "compatLetter",
        "compatProof",
    ]
    signedDate: str = Field(default="", max_length=10)
    voltageKv: str = Field(default="", max_length=5)
    scope: str = Field(default="", max_length=500)

    def record(self) -> types.Material:
        """投影单项已校验的材料引用，返回内部字段，不读取原件。"""
        return types.Material(
            self.id, self.revision, self.purpose, self.signedDate, self.voltageKv, self.scope
        )


class Recalculate(Write):
    ruleVersion: Version
    materials: list[MaterialInput] | None = Field(default=None, max_length=500)
    confirmed: StrictBool = False


class Historical(Body):
    kind: Literal["history"]
    id: Positive
    revision: Positive
    page: Positive


class Choice(Confirmation):
    ruleVersion: Version
    finding: str = Field(min_length=1, max_length=100)
    action: Literal["deferred", "manual_note", "added_asset", "referenced_history"]
    reason: str = Field(default="", max_length=2000)
    material: MaterialInput | None = None
    source: Historical | None = None


@router.get("/matches")
def overview(identifier: Identifier, revision: Revision, ctx: Ctx) -> match_views.MatchOverview:
    """按当前项目版获取匹配和报价，旧结果失效时仅保留有效输入。越级、越权拒绝。"""
    return match_views.overview(ctx.db, ctx.actor, identifier, revision)


@router.post("/match-recalculations", status_code=202)
def recalculate(
    identifier: Identifier, form: Recalculate, ctx: Ctx, background: BackgroundTasks
) -> Receipt:
    """启动规则判断和授权候选检索，返回原任务号。指定全量材料须明确确认，旧版本拒绝。"""
    if form.materials is not None and not form.confirmed:
        raise BusinessError(Code.BAD)
    chosen = tuple(m.record() for m in form.materials) if form.materials is not None else None
    result = matching.enqueue(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, form.ruleVersion, chosen
    )
    background.add_task(match_tasks.dispatch, ctx.db, ctx.actor, ctx.matching, result["job"])
    return result


@router.post("/decisions")
def decide(identifier: Identifier, form: Choice, ctx: Ctx) -> decisions.Result:
    """按当前缺口提交四选一，返回复核风险及是否转终审。非法材料或理由不足拒绝。"""
    ref = form.source
    source = types.Evidence(ref.kind, ref.id, ref.revision, ref.page) if ref else None
    choice = types.Decision(form.finding, form.action, form.reason, source)
    return decisions.decide(
        ctx.db,
        ctx.actor,
        identifier,
        form.requestId,
        form.revision,
        form.ruleVersion,
        choice,
        form.material.record() if form.material else None,
    )
