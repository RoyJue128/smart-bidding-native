# 接收资料库的同源 JSON 请求，限定字段形状和公开的返回投影。
# 不处理存储路径，不允许外部指定组织、对象键、识别分数或索引内容。
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import Field, StrictBool, field_validator

from apps.api.routers.context import Body, Context, Identifier, Write
from apps.api.services import library, library_tasks, retrieval, uploads
from apps.api.services import library_views as views
from apps.api.services.access import Receipt

router = APIRouter(prefix="/api")
Ctx = Annotated[Context, Depends()]
Category = Literal["company", "qualification", "contract", "product", "template"]
Keyword = Annotated[str, Query(max_length=120)]
Revision = Annotated[int, Query(ge=1, le=9007199254740991)]
PageNumber = Annotated[int, Query(ge=1, le=2000)]


class File(Body):
    name: str = Field(min_length=1, max_length=255)
    mime: str = Field(min_length=1, max_length=120)
    contentBase64: str = Field(repr=False)


class Upload(Write):
    title: str = Field(min_length=1, max_length=120, pattern=r"^[^\x00-\x1F]+$")
    file: File


class NewAsset(Upload):
    category: Category
    replaceId: int | None = Field(default=None, ge=1, le=9007199254740991, strict=True)
    confirmed: StrictBool = False


class Confirmation(Write):
    confirmed: StrictBool

    @field_validator("confirmed")
    @classmethod
    def _confirm(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请先二次确认。")
        return value


class Review(Confirmation):
    fields: dict[str, str]


def submit(ctx: Context, background: BackgroundTasks, result: Receipt) -> Receipt:
    """输入已授权回执，通知原任务并原样返回。任务不存在时不通知。"""
    if "job" in result:
        background.add_task(library_tasks.dispatch, ctx.db, ctx.actor, ctx.tools, result["job"])
    return result


@router.get("/knowledge-assets")
def listing(
    ctx: Ctx, keyword: Keyword = "", category: Category | Literal["all"] = "all"
) -> views.Page[views.Asset]:
    """按关键词和分类返回本组织的资料及预警统计，越权拒绝。"""
    return views.assets(ctx.db, ctx.actor, keyword, category)


@router.get("/knowledge-assets/{identifier}")
def detail(identifier: Identifier, ctx: Ctx) -> views.Asset:
    """按资料编号取当前版详情，越权或已删除拒绝。"""
    return views.asset(ctx.db, ctx.actor, identifier)


@router.post("/knowledge-assets", status_code=202)
def upload(form: NewAsset, ctx: Ctx, background: BackgroundTasks) -> Receipt:
    """输入分类、标题和文件，返回资料版本及任务号。替换需确认，格式或大小不符拒绝。"""
    file = form.file
    content = uploads.decode(file.name, file.mime, file.contentBase64, history=False)
    item = library.Entry(
        "asset", form.title, file.mime, id=form.replaceId or 0, category=form.category
    )
    result = library.ingest(
        ctx.db,
        ctx.actor,
        ctx.tools.storage,
        form.requestId,
        item,
        content,
        expected=form.revision,
        confirmed=form.confirmed,
    )
    return submit(ctx, background, result)


@router.patch("/knowledge-assets/{identifier}", status_code=202)
def review(identifier: Identifier, form: Review, ctx: Ctx, background: BackgroundTasks) -> Receipt:
    """按当前资料版本人工复核全部字段，返回更新任务。字段不全或版本过期拒绝。"""
    result = library.review(
        ctx.db, ctx.actor, form.requestId, identifier, form.revision, form.fields
    )
    return submit(ctx, background, result)


@router.delete("/knowledge-assets/{identifier}")
def remove(identifier: Identifier, form: Confirmation, ctx: Ctx) -> Receipt:
    """按版本二次确认撤下资料，返回回执。未确认或过期拒绝。"""
    return library.remove(ctx.db, ctx.actor, form.requestId, "asset", identifier, form.revision)


@router.get("/knowledge-assets/{identifier}/previews")
def preview(identifier: Identifier, revision: Revision, page: PageNumber, ctx: Ctx) -> views.Image:
    """输入资料号、页和版本，返回水印页。无权、过期或页码无效拒绝。"""
    return views.preview(ctx.db, ctx.actor, ctx.tools, "asset", identifier, revision, page)


@router.get("/retrievals")
def search(
    ctx: Ctx,
    keyword: Keyword,
    kind: Literal["all", "asset", "history"] = "all",
    limit: Annotated[int, Query(ge=1, le=30)] = 10,
) -> list[retrieval.Match]:
    """以关键词、来源和条数取当前授权片段。空关键词或本机向量不可用拒绝。"""
    return retrieval.retrieve(ctx.db, ctx.actor, ctx.tools.embedder, keyword, kind, limit)
