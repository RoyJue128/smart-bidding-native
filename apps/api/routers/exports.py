# 正式导出与线下归档是两次独立的人工作业，均需明确二次确认。
# 不从请求接收任意路径、导出文件名、私桶键或跨项目引用。
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from pydantic import Field

from apps.api.routers.assets import Confirmation
from apps.api.routers.context import Context, Identifier
from apps.api.services import exports, library_tasks, review_tasks, reviews
from apps.api.services.review_files import MIMES

router = APIRouter(prefix="/api/projects/{identifier}")
Ctx = Annotated[Context, Depends()]
Format = Literal["docx", "pdf"]
Number = Annotated[int, Field(ge=1, le=9007199254740991, strict=True)]


class Publish(Confirmation):
    review: Number
    formats: tuple[Format, ...] = Field(
        min_length=1, max_length=2, json_schema_extra={"uniqueItems": True}
    )


class Submitted(Confirmation):
    mode: Literal["submitted"]
    snapshot: Number


class Abandoned(Confirmation):
    mode: Literal["abandoned"]


@router.post("/exports", status_code=202)
def publish(
    identifier: Identifier, form: Publish, ctx: Ctx, background: BackgroundTasks
) -> reviews.Receipt:
    """确认并申请定稿。仅返回排队回执，未处理的红项或无效扫描阻断。"""
    result = reviews.export(
        ctx.db,
        ctx.actor,
        identifier,
        form.requestId,
        form.revision,
        form.review,
        form.formats,
        form.confirmed,
    )
    background.add_task(review_tasks.dispatch, ctx.db, ctx.actor, ctx.reviewing, result["job"])
    return result


@router.get(
    "/exports/{snapshot}",
    response_class=Response,
    responses={
        200: {
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}} for mime in MIMES.values()
            }
        }
    },
)
def download(identifier: Identifier, snapshot: Identifier, format: Format, ctx: Ctx) -> Response:
    """按当前正式快照下载已选格式。与阶段五水印草稿分离，未发布或摘要不符拒绝。"""
    raw = exports.download(ctx.db, ctx.actor, ctx.tools.storage, identifier, snapshot, format)
    return Response(
        raw,
        media_type=MIMES[format],
        headers={
            "Content-Disposition": f'attachment; filename="final.{format}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/archives")
def archive(
    identifier: Identifier, form: Submitted | Abandoned, ctx: Ctx, background: BackgroundTasks
) -> exports.Archived:
    """线下已投后明确归档，双选只沉淀 PDF。中止不创建历史或任务。"""
    snapshot = form.snapshot if isinstance(form, Submitted) else None
    result = exports.archive(
        ctx.db,
        ctx.actor,
        ctx.tools.storage,
        identifier,
        form.requestId,
        form.revision,
        form.mode,
        snapshot,
        form.confirmed,
    )
    if result.job:
        background.add_task(library_tasks.dispatch, ctx.db, ctx.actor, ctx.tools, result.job)
    return result
