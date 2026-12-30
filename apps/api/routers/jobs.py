# 只接受版本化的用户重试与取消动作，刷新通过原任务号续读。
# 不接受外部进度覆盖和任意任务执行请求。
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends

from apps.api.routers.context import Context, Identifier, Write
from apps.api.services import (
    access,
    author_state,
    author_tasks,
    jobs,
    layout_tasks,
    library_tasks,
    match_tasks,
    review_tasks,
    tender_tasks,
)
from apps.api.services.catalog import JOB_TYPES
from apps.api.services.match_state import MATCH_JOB
from apps.api.services.tender_state import TASKS

router = APIRouter(prefix="/api/jobs")
Ctx = Annotated[Context, Depends()]


@router.get("")
def listing(ctx: Ctx, background: BackgroundTasks) -> list[access.Job]:
    """读取当前组织任务列表，身份无效时拒绝。"""
    items = access.list_jobs(ctx.db, ctx.actor)
    for item in items:
        _notify(item, ctx, background)
    return items


@router.get("/{identifier}")
def read(identifier: Identifier, ctx: Ctx, background: BackgroundTasks) -> access.Job:
    """读取指定任务的进度，跨组织时拒绝。"""
    item = access.get_job(ctx.db, ctx.actor, identifier)
    _notify(item, ctx, background)
    return item


def _notify(item: access.Job, ctx: Context, background: BackgroundTasks) -> None:
    if item.status != "queued" or not item.current:
        return
    if item.kind == jobs.INITIALIZE:
        background.add_task(jobs.dispatch, ctx.db, ctx.actor, item.id)
    elif item.kind in review_tasks.TASKS:
        background.add_task(review_tasks.dispatch, ctx.db, ctx.actor, ctx.reviewing, item.id)
    elif item.kind == layout_tasks.LAYOUT_JOB:
        background.add_task(layout_tasks.dispatch, ctx.db, ctx.actor, ctx.rendering, item.id)
    elif item.kind in author_state.TASKS:
        background.add_task(author_tasks.dispatch, ctx.db, ctx.actor, ctx.writing, item.id)
    elif item.kind == MATCH_JOB:
        background.add_task(match_tasks.dispatch, ctx.db, ctx.actor, ctx.matching, item.id)
    elif item.kind in TASKS:
        background.add_task(tender_tasks.dispatch, ctx.db, ctx.actor, ctx.tenders, item.id)
    elif item.kind in JOB_TYPES:
        background.add_task(library_tasks.dispatch, ctx.db, ctx.actor, ctx.tools, item.id)


@router.post("/{identifier}/retries", status_code=202)
def retry(
    identifier: Identifier, form: Write, ctx: Ctx, background: BackgroundTasks
) -> access.Receipt:
    """在原任务重新开始，返回版本化回执，无效状态抛 JOB。"""
    result = jobs.control(ctx.db, ctx.actor, identifier, form.requestId, form.revision, True)
    _notify(access.get_job(ctx.db, ctx.actor, identifier), ctx, background)
    return result


@router.post("/{identifier}/cancellations")
def cancel(identifier: Identifier, form: Write, ctx: Ctx) -> access.Receipt:
    """按版本取消任务，返回新版本，无效状态抛 JOB。"""
    return jobs.control(ctx.db, ctx.actor, identifier, form.requestId, form.revision, False)
