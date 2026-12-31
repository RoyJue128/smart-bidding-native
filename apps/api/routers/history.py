# 历史投标书库的公开查询和人工操作入口，历史上传只产生本地来源。
# 系统归档由内部服务负责，不从网页接收来源、归档绑定或清洗证明。
from typing import Literal

from fastapi import APIRouter, BackgroundTasks
from pydantic import Field

from apps.api.routers.assets import Confirmation, Ctx, Keyword, PageNumber, Revision, Upload, submit
from apps.api.routers.context import Identifier
from apps.api.services import library, uploads
from apps.api.services import library_views as views
from apps.api.services.access import Receipt

router = APIRouter(prefix="/api/history-bids")
Outcome = Literal["won", "submitted", "lost"]


class NewBid(Upload):
    outcome: Outcome
    bidCode: str = Field(default="", max_length=120, pattern=r"^[^\x00-\x1F]*$")
    submittedAt: str | None = None


class Mark(Confirmation):
    outcome: Outcome


@router.get("")
def listing(
    ctx: Ctx,
    keyword: Keyword = "",
    source: Literal["all", "local_upload", "system_archive"] = "all",
    outcome: Outcome | Literal["all"] = "all",
) -> views.Page[views.Bid]:
    """按关键词、来源和结果返回成品及统计，非法筛选项拒绝。"""
    return views.history(ctx.db, ctx.actor, keyword, source, outcome)


@router.get("/{identifier}")
def detail(identifier: Identifier, ctx: Ctx) -> views.Bid:
    """按代号取历史投标书和已清洗块，不存在或无权拒绝。"""
    return views.bid(ctx.db, ctx.actor, identifier)


@router.post("", status_code=202)
def upload(form: NewBid, ctx: Ctx, background: BackgroundTasks) -> Receipt:
    """输入成品及投标信息，返回拆解任务。格式、大小或元数据无效拒绝。"""
    file = form.file
    content = uploads.decode(file.name, file.mime, file.contentBase64, history=True)
    item = library.Entry(
        "history",
        form.title,
        file.mime,
        outcome=form.outcome,
        bid_code=form.bidCode,
        submitted_at=form.submittedAt,
    )
    result = library.ingest(
        ctx.db, ctx.actor, ctx.tools.storage, form.requestId, item, content, expected=form.revision
    )
    return submit(ctx, background, result)


@router.patch("/{identifier}", status_code=202)
def update(identifier: Identifier, form: Mark, ctx: Ctx, background: BackgroundTasks) -> Receipt:
    """按当前版本更新人工确认的结果，返回索引任务。版本过期、结果非法拒绝。"""
    result = library.mark(
        ctx.db, ctx.actor, form.requestId, identifier, form.revision, form.outcome
    )
    return submit(ctx, background, result)


@router.delete("/{identifier}")
def remove(identifier: Identifier, form: Confirmation, ctx: Ctx) -> Receipt:
    """按版本撤下历史项，返回删除版本。未确认或无权限拒绝。"""
    return library.remove(ctx.db, ctx.actor, form.requestId, "history", identifier, form.revision)


@router.get("/{identifier}/previews")
def preview(identifier: Identifier, revision: Revision, page: PageNumber, ctx: Ctx) -> views.Image:
    """按编号、页号及版本取历史成品水印页。无权或版本失效拒绝。"""
    return views.preview(ctx.db, ctx.actor, ctx.tools, "history", identifier, revision, page)
