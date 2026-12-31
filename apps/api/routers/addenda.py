# 开标前追加补遗，并为范围不明的差异提供人工核对入口。
# 不接收客户端生成的差异清单或跨项目引用。
from typing import Literal

from fastapi import APIRouter, BackgroundTasks

from apps.api.routers.assets import File
from apps.api.routers.context import Identifier, Write
from apps.api.routers.tenders import Anchor, Ctx, submit
from apps.api.services import addenda, tenders
from apps.api.services.access import Receipt

router = APIRouter(prefix="/api/projects/{identifier}")


class Supplement(Write):
    file: File


class Resolution(Write):
    anchorId: Anchor
    action: Literal["add", "replace", "delete"]
    target: Anchor | None = None


@router.post("/addenda", status_code=202)
def append(
    identifier: Identifier, form: Supplement, ctx: Ctx, background: BackgroundTasks
) -> Receipt:
    """按内容去重并返回补遗任务。仅限 PDF 或 DOCX，最多 52428800 字节，开标后拒绝。"""
    return submit(
        ctx, background, form, form.file, tenders.Upload(form.file.mime), identifier, addendum=True
    )


@router.post("/addendum-resolutions")
def resolve(identifier: Identifier, form: Resolution, ctx: Ctx) -> Receipt:
    """按补遗锚点人工指定动作并返回新版本。替换和删除须提交原条款锚点，新增不传。"""
    return addenda.resolve_change(
        ctx.db,
        ctx.actor,
        identifier,
        form.requestId,
        form.revision,
        form.anchorId,
        form.action,
        form.target,
    )
