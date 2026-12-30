# 逐章写作、草稿、版本和确认的接入边界。正文精确保留空格和换行。
# 仅接受人工指明的版本和动作，拒绝写入服务生成的表格、摘要或审计值。
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Path
from pydantic import ConfigDict, Field, StrictBool

from apps.api.routers.assets import Confirmation, Revision
from apps.api.routers.context import Identifier, Write
from apps.api.routers.matches import Positive, Version
from apps.api.routers.tenders import Ctx
from apps.api.services import author_tasks, author_views, sections
from apps.api.services.access import Receipt

router = APIRouter(prefix="/api/projects/{identifier}/sections")
Chapter = Annotated[str, Path(pattern=r"^[a-z0-9-]{1,64}$")]


class ChapterRequest(Write):
    version: Version


class TextEdit(ChapterRequest):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    action: Literal["save", "append", "replace"]
    text: str | None = Field(default=None, max_length=100000, repr=False)
    paragraph: Positive | None = None
    confirmed: StrictBool = False


class Approval(Confirmation):
    version: Version


class Restoration(Approval):
    sourceVersion: Positive


@router.get("")
def overview(identifier: Identifier, revision: Revision, ctx: Ctx) -> author_views.Contents:
    """输入当前项目版本，返回本包各章。大纲未确认、越权或上游过期拒绝。"""
    return author_views.contents(ctx.db, ctx.actor, identifier, revision)


@router.post("/{section}/drafts", status_code=202)
def draft(
    identifier: Identifier,
    section: Chapter,
    form: ChapterRequest,
    ctx: Ctx,
    background: BackgroundTasks,
) -> Receipt:
    """人工请求本章草稿，返回任务号。表格、错版或未授权章节拒绝。"""
    saved = author_tasks.enqueue(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, section, form.version
    )
    background.add_task(author_tasks.dispatch, ctx.db, ctx.actor, ctx.writing, saved["job"])
    return saved


@router.put("/{section}")
def save(identifier: Identifier, section: Chapter, form: TextEdit, ctx: Ctx) -> Receipt:
    """输入项目版与章节版，返回保存回执。并发更改或未确认覆盖拒绝。"""
    write = sections.Edit(form.version, form.action, form.text, form.paragraph, form.confirmed)
    return sections.modify(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, section, write
    )


@router.get("/{section}/versions")
def versions(
    identifier: Identifier, section: Chapter, revision: Revision, ctx: Ctx
) -> sections.Versions:
    """按已授权章和版本返回历次正文以供比较。陈旧引用和跨项目访问拒绝。"""
    return sections.versions(ctx.db, ctx.actor, identifier, revision, section)


@router.post("/{section}/restorations")
def restore(identifier: Identifier, section: Chapter, form: Restoration, ctx: Ctx) -> Receipt:
    """人工确认复制历史正文为新版本。错版、非旧版或非文字章拒绝。"""
    write = sections.Edit(
        form.version, "restore", confirmed=form.confirmed, source=form.sourceVersion
    )
    return sections.modify(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, section, write
    )


@router.post("/{section}/confirmations")
def confirm(identifier: Identifier, section: Chapter, form: Approval, ctx: Ctx) -> Receipt:
    """人工确认本章及版本，返回当前正文版与新项目版。缺正文或错版拒绝。"""
    write = sections.Edit(form.version, "confirm", confirmed=form.confirmed)
    return sections.modify(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, section, write
    )
