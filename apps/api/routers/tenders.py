# 招标原件、选包、六表和人工确认的同源入口。
# 外部只提交当前版本和不透明锚点，不指定文件键、页码、分数或成员。
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import Field

from apps.api.routers.assets import Confirmation, File, Revision
from apps.api.routers.context import Context, Identifier, Number, Write
from apps.api.services import (
    decisions,
    layout,
    outline,
    sections,
    tender_tasks,
    tender_views,
    tenders,
    uploads,
)
from apps.api.services.access import Receipt

router = APIRouter(prefix="/api/projects/{identifier}")
Ctx = Annotated[Context, Depends()]
Anchor = Annotated[str, Field(pattern=r"^d[1-9][0-9]{0,18}-[1-9][0-9]{0,8}$")]


class Metadata(Write):
    tenderCode: str = Field(default="", max_length=120, pattern=r"^[^\x00-\x1F]*$")
    maxBidLimitWan: str | None = Field(
        default=None,
        pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,2})?$",
        description="最高投标限价，万元，正数，最多两位小数。",
    )


class Primary(Metadata):
    file: File


class Selection(Write):
    package: str = Field(min_length=1, max_length=120)


class ReviewClauses(Write):
    mode: Literal["single", "batch", "revoke"]
    items: list[Anchor] = Field(min_length=1, max_length=50000)
    edits: dict[Anchor, str] = Field(default_factory=dict)


def submit(
    ctx: Context,
    background: BackgroundTasks,
    form: Write,
    file: File,
    upload: tenders.Upload,
    project: int | None = None,
    *,
    addendum: bool = False,
) -> Receipt:
    """校验 PDF 或 DOCX，返回异步任务。实际字节数大于 52428800 或格式错误拒绝。"""
    content = uploads.decode(file.name, file.mime, file.contentBase64, history=True)
    result = tenders.upload_file(
        ctx.db,
        ctx.actor,
        ctx.tenders.storage,
        form.requestId,
        form.revision,
        upload,
        content,
        project,
        addendum=addendum,
    )
    background.add_task(tender_tasks.dispatch, ctx.db, ctx.actor, ctx.tenders, result["job"])
    return result


@router.post("/tender-documents", status_code=202)
def upload(identifier: Identifier, form: Primary, ctx: Ctx, background: BackgroundTasks) -> Receipt:
    """为空项目补传原件，返回扫描任务。仅限 PDF 或 DOCX，最多 52428800 字节，重复上传拒绝。"""
    record = tenders.Upload(form.file.mime, code=form.tenderCode, limit=form.maxBidLimitWan)
    return submit(ctx, background, form, form.file, record, identifier)


@router.get("/tables")
def tables(identifier: Identifier, revision: Revision, ctx: Ctx) -> tender_views.Overview:
    """按项目当前版本返回拆解进度、包清单和授权六表。旧版本或越权拒绝。"""
    return tender_views.overview(ctx.db, ctx.actor, identifier, revision)


@router.get("/previews")
def preview(
    identifier: Identifier, revision: Revision, anchorId: Annotated[Anchor, Query()], ctx: Ctx
) -> tender_views.Highlight:
    """按本版条款或差异锚点返回本人水印单页和左上原点归一框。定位不明确时拒绝。"""
    return tender_views.preview(ctx.db, ctx.actor, ctx.tenders, identifier, revision, anchorId)


@router.post("/packages", status_code=202)
def select(
    identifier: Identifier, form: Selection, ctx: Ctx, background: BackgroundTasks
) -> Receipt:
    """人工选择一个已解析标包后返回拆解任务。整本传 all，未知包或重复选择拒绝。"""
    result = tenders.select(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, form.package
    )
    background.add_task(tender_tasks.dispatch, ctx.db, ctx.actor, ctx.tenders, result["job"])
    return result


@router.post("/clause-confirmations")
def review(identifier: Identifier, form: ReviewClauses, ctx: Ctx) -> Receipt:
    """人工逐条确认、校正、撤销或批量确认，返回接受和跳过数量。批量跳过红项、关键和低置信项。"""
    return tenders.confirm(
        ctx.db,
        ctx.actor,
        identifier,
        form.requestId,
        form.revision,
        form.mode,
        tuple(form.items),
        form.edits,
    )


@router.post("/stages/{number}/confirmations")
def finish(identifier: Identifier, number: Number, form: Confirmation, ctx: Ctx) -> Receipt:
    """明确确认阶段一至五，返回项目新版本和下一阶段。未完成复核或越级拒绝。"""
    if number == 5:
        return layout.finish(
            ctx.db, ctx.actor, ctx.tools.storage, identifier, form.requestId, form.revision
        )
    if number == 4:
        return sections.finish(ctx.db, ctx.actor, identifier, form.requestId, form.revision)
    if number == 3:
        return outline.finish(ctx.db, ctx.actor, identifier, form.requestId, form.revision)
    if number == 2:
        return decisions.finish(ctx.db, ctx.actor, identifier, form.requestId, form.revision)
    return tenders.finish(ctx.db, ctx.actor, identifier, form.requestId, form.revision, number)
