# 工作区列表、建项和阶段入口，只转换输入及输出。
# 不执行阶段算法、数据库语句或助手工具。
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import AwareDatetime, Field

from apps.api.routers.assets import File
from apps.api.routers.context import Context, Identifier, Number, Write
from apps.api.routers.tenders import Metadata, submit
from apps.api.services import access, jobs, projects, tenders
from apps.api.services import assistant as chat

router = APIRouter(prefix="/api/projects")
Ctx = Annotated[Context, Depends()]


class NewProject(Metadata):
    revision: int = Field(default=0, strict=True, ge=0, le=0)
    file: File | None = None
    title: str | None = Field(
        default=None, min_length=1, max_length=120, pattern=r"^[^\x00-\x1F]+$"
    )
    deadline: AwareDatetime | None = None


class ToolRequest(Write):
    stage: int = Field(ge=1, le=6, strict=True)
    skill: str = Field(min_length=1, max_length=80)


@router.get("")
def listing(
    ctx: Ctx,
    keyword: Annotated[str, Query(max_length=120)] = "",
    status: Literal["all", "drafting", "review"] = "all",
) -> list[access.Project]:
    """按名称和状态返回可见的项目列表。会话无效时拒绝。"""
    return access.list_projects(ctx.db, ctx.actor, keyword, status)


@router.post("", status_code=202)
def create(form: NewProject, ctx: Ctx, background: BackgroundTasks) -> access.Receipt:
    """新建项目并返回任务。可附 PDF 或 DOCX 原件，最多 52428800 字节。无文件需标题。"""
    if form.file is not None:
        record = tenders.Upload(
            form.file.mime,
            form.title or "未命名项目",
            form.deadline,
            form.tenderCode,
            form.maxBidLimitWan,
        )
        return submit(ctx, background, form, form.file, record)
    if not form.title or form.tenderCode or form.maxBidLimitWan is not None:
        raise access.BusinessError(access.Code.BAD)
    result = projects.create(ctx.db, ctx.actor, form.requestId, form.title, form.deadline)
    background.add_task(jobs.dispatch, ctx.db, ctx.actor, result["job"])
    return result


@router.get("/{identifier}")
def project(identifier: Identifier, ctx: Ctx) -> access.Project:
    """按项目号打开工作区，越权拒绝。"""
    return projects.open_project(ctx.db, ctx.actor, identifier)


@router.get("/{identifier}/stages/{number}")
def stage(identifier: Identifier, number: Number, ctx: Ctx) -> access.Project:
    """按项目号和阶段读取工作区，前置不满足返回 409。"""
    return projects.open_project(ctx.db, ctx.actor, identifier, number)


@router.post("/{identifier}/assistant-requests")
def assistant(identifier: Identifier, form: ToolRequest, ctx: Ctx) -> access.Receipt:
    """提交助手技能请求，返回可用任务代号，越权或未开放时拒绝。"""
    return projects.assistant(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, form.stage, form.skill
    )


class Message(Write):
    revision: int = Field(ge=1, le=9007199254740991, strict=True)
    stage: int = Field(ge=1, le=6, strict=True)
    message: str = Field(min_length=1, max_length=1000, pattern=r"^[^\x00]+$")


@router.post("/{identifier}/assistant-messages")
def message(identifier: Identifier, form: Message, ctx: Ctx) -> chat.Answer:
    """提交当前项目阶段的问题，返回只读建议或离线说明。请求号已用、版本或权限失效时拒绝。"""
    question = chat.Question(identifier, form.revision, form.stage, form.requestId, form.message)
    return chat.ask(ctx.db, ctx.sessions, ctx.session, question, ctx.online, ctx.screening)
