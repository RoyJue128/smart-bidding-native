# 同源终审读取及人工操作，只接收项目版、当次证明或本轮问题号。
# 任务回执只表示排队，发布结果需重新读取终审快照。
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import Field

from apps.api.routers.assets import Confirmation, Revision
from apps.api.routers.context import Context, Identifier, Write
from apps.api.services import review_tasks, review_views, reviews

router = APIRouter(prefix="/api/projects/{identifier}")
Ctx = Annotated[Context, Depends()]


class Scan(Write):
    proofId: str = Field(pattern="^[a-f0-9]{64}$")


class Waive(Confirmation):
    review: int = Field(ge=1, le=9007199254740991, strict=True)
    issue: str = Field(pattern="^i-[1-9][0-9]{0,15}$")
    reason: str = Field(min_length=8, max_length=2000, description="去空白后至少八字，逐项确认。")


@router.get("/reviews")
def overview(identifier: Identifier, revision: Revision, ctx: Ctx) -> review_views.ReviewView:
    """读取本版终审及当前处置。简报为扫描时快照，旧版需重扫。"""
    return review_views.overview(ctx.db, ctx.actor, identifier, revision)


@router.post("/reviews", status_code=202)
def enqueue(
    identifier: Identifier, form: Scan, ctx: Ctx, background: BackgroundTasks
) -> reviews.Receipt:
    """按排版证明启动本机五检，返回任务号。新一轮不沿用既有决定。"""
    result = reviews.enqueue(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, form.proofId
    )
    background.add_task(review_tasks.dispatch, ctx.db, ctx.actor, ctx.reviewing, result["job"])
    return result


@router.post("/waivers")
def waive(identifier: Identifier, form: Waive, ctx: Ctx) -> reviews.Receipt:
    """对当前扫描的单个问题留痕。不可豁免前置审核和零差异检查。"""
    return reviews.waive(
        ctx.db,
        ctx.actor,
        identifier,
        form.requestId,
        form.revision,
        form.review,
        form.issue,
        form.reason,
        form.confirmed,
    )
