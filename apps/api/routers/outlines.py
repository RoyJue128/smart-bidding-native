# 同源阶段三大纲接口。只传递用户可编辑结构，不接收审批结果或项目归属。
# 评分来源、必答章和证据版本由服务端独立核验。
from typing import Literal

from fastapi import APIRouter, BackgroundTasks
from pydantic import Field, StrictBool

from apps.api.routers.assets import Revision
from apps.api.routers.context import Body, Identifier, Write
from apps.api.routers.matches import Positive
from apps.api.routers.tenders import Ctx
from apps.api.services import author_tasks, author_views, outline
from apps.api.services.access import Receipt

router = APIRouter(prefix="/api/projects/{identifier}")


class AssetLink(Body):
    kind: Literal["asset"]
    id: Positive
    revision: Positive
    page: Positive


class OutlineNode(Body):
    id: str = Field(pattern=r"^[a-z0-9-]{1,64}$")
    parent: str = Field(pattern=r"^[a-z0-9-]{0,64}$")
    title: str = Field(max_length=200)
    scores: list[str]
    assets: list[AssetLink]
    anchor: str
    mode: Literal["text", "template", "opening", "details", "business", "technical", "key"]
    mandatory: StrictBool

    def record(self) -> author_views.Node:
        """将一条网页结构转换成不可变输入，不自动采信来源。"""
        links = tuple(author_views.Evidence(a.kind, a.id, a.revision, a.page) for a in self.assets)
        return author_views.Node(
            self.id,
            self.parent,
            self.title,
            tuple(self.scores),
            links,
            self.anchor,
            self.mode,
            self.mandatory,
        )


class Tree(Write):
    nodes: list[OutlineNode] = Field(min_length=1, max_length=1000)
    confirmed: StrictBool = False


@router.get("/outlines/1")
def read(identifier: Identifier, revision: Revision, ctx: Ctx) -> author_views.OutlineView:
    """以当前项目版本返回唯一大纲和缺失项。越级或越权拒绝。"""
    return author_views.outline(ctx.db, ctx.actor, identifier, revision)


@router.post("/outline-plans", status_code=202)
def plan(identifier: Identifier, form: Write, ctx: Ctx, background: BackgroundTasks) -> Receipt:
    """人工启动本版规划并返回任务回执，来源不足或重复规划拒绝。"""
    saved = author_tasks.enqueue(ctx.db, ctx.actor, identifier, form.requestId, form.revision)
    background.add_task(author_tasks.dispatch, ctx.db, ctx.actor, ctx.writing, saved["job"])
    return saved


@router.put("/outlines/1")
def save(identifier: Identifier, form: Tree, ctx: Ctx) -> outline.SavedOutline:
    """按期望版本保存完整结构并返回覆盖情况，删章未确认、法定章改写或错版拒绝。"""
    nodes = tuple(n.record() for n in form.nodes)
    return outline.modify(
        ctx.db, ctx.actor, identifier, form.requestId, form.revision, nodes, form.confirmed
    )
