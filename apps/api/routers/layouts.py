# 本机排版仅接受参数、项目版本与用户动作，不接收正文、对象地址或判定结果。
# 水印草稿按本次项目及证明交付二进制，不提供通用文件下载。
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from pydantic import Field, StrictBool

from apps.api.routers.assets import Confirmation, PageNumber, Revision
from apps.api.routers.context import Body, Context, Identifier, Write
from apps.api.services import layout, layout_tasks, layout_views
from apps.api.services.library_views import Image
from apps.api.services.uploads import WORD

router = APIRouter(prefix="/api/projects/{identifier}")
Ctx = Annotated[Context, Depends()]


class Style(Body):
    marginTop: str = Field(pattern=r"^(?:[1-4]\.[0-9]{2}|5\.00)$")
    fontLabel: Literal["宋体", "仿宋", "黑体"]
    lineHeight: Literal["1.25", "1.5", "1.75"]
    showSealBox: StrictBool


class Submit(Write):
    source: Literal["manual", "suggestion"]
    config: Style


class Draft(Confirmation):
    proofId: str = Field(pattern="^[a-f0-9]{64}$")


@dataclass(frozen=True)
class Ignored:
    id: int
    revision: int
    ignored: bool = True


@router.get("/layouts")
def overview(identifier: Identifier, revision: Revision, ctx: Ctx) -> layout_views.LayoutView:
    """读取本版排版参数、检查结果和逐字证明，失效版隐藏旧证明。"""
    return layout_views.overview(ctx.db, ctx.actor, identifier, revision)


@router.post("/layouts", status_code=202)
def enqueue(
    identifier: Identifier, form: Submit, ctx: Ctx, background: BackgroundTasks
) -> layout.Receipt:
    """人工提交排版或明确采纳本地版式建议，返回项目新版本与任务号。"""
    cfg = form.config
    config = layout.LayoutConfig(cfg.marginTop, cfg.fontLabel, cfg.lineHeight, cfg.showSealBox)
    result = layout.enqueue(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, config, form.source
    )
    background.add_task(layout_tasks.dispatch, ctx.db, ctx.actor, ctx.rendering, result["job"])
    return result


@router.post("/layout-suggestions/ignore")
def ignore(identifier: Identifier, form: Write, ctx: Ctx) -> Ignored:
    """忽略本次建议，返回当前版本；不更改样式和正文。"""
    result = layout.ignore(ctx.db, ctx.actor, identifier, form.requestId, form.revision)
    return Ignored(result["id"], result["revision"])


@router.get("/layout-previews")
def preview(identifier: Identifier, revision: Revision, page: PageNumber, ctx: Ctx) -> Image:
    """返回所选页的账号水印 PNG。旧版、未授权或无证据请求拒绝。"""
    return layout_views.preview(ctx.db, ctx.actor, ctx.tools, identifier, revision, page)


@router.post(
    "/draft-exports",
    response_class=Response,
    responses={200: {"content": {WORD: {"schema": {"type": "string", "format": "binary"}}}}},
)
def draft(identifier: Identifier, form: Draft, ctx: Ctx) -> Response:
    """二次确认后返回经逐页核验的内部水印 DOCX 草稿。证明缺失或变化拒绝。"""
    data = layout.draft(
        ctx.db,
        ctx.actor,
        ctx.tools.storage,
        identifier,
        form.requestId,
        form.revision,
        form.proofId,
    )
    return Response(
        data,
        media_type=WORD,
        headers={
            "Content-Disposition": 'attachment; filename="draft.docx"',
            "Cache-Control": "private, no-store",
        },
    )
