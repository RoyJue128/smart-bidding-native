# 项目创建、阶段准入及助手权限编排。
# M1 提供空项目与受控离线入口，尚无业务凭据时不授予阶段确认权。
from datetime import datetime
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Project, Receipt, Transaction
from apps.api.domain.workflow import Actor, Stage, authorize
from apps.api.services.audit import UnavailableAction, change, scoped
from apps.api.services.author_state import require_book
from apps.api.services.jobs import enqueue_initial
from apps.api.services.layout import require_layout
from apps.api.services.match_state import require_confirmed
from apps.api.services.review_state import published
from apps.api.services.tender_state import require_stage


def create(
    db: Database, actor: Actor, request: UUID, title: str, deadline: datetime | None
) -> Receipt:
    """输入项目元数据和请求号，原子创建六段工作区和任务，返回代号。重放冲突抛 DUPLICATE。"""

    def perform(tx: Transaction) -> Receipt:
        project = tx.new_project(title, deadline)
        job = enqueue_initial(tx, project, 1, request)
        return {"id": project, "revision": 1, "job": job}

    return change(
        db, actor, request, "新建项目", "", [title, deadline and deadline.isoformat()], perform
    )


def open_project(db: Database, actor: Actor, identifier: int, stage: int | None = None) -> Project:
    """按组织和可选目标阶段读取项目。跨组织抛 DENIED，尝试越级抛 STAGE。"""
    try:
        with scoped(db, actor) as tx:
            result = tx.project(identifier)
            if stage is not None:
                require(tx, result, stage)
            return result
    except BusinessError as error:
        if error.code not in {Code.DENIED, Code.STAGE}:
            raise
        with scoped(db, actor) as log:
            target = "项目" if error.code == Code.DENIED else f"项目/{identifier}"
            log.log(uuid4(), "访问项目" if stage is None else "访问阶段", target, "已拒绝")
        raise


def assistant(
    db: Database,
    actor: Actor,
    identifier: int,
    request: UUID,
    revision: int,
    stage: int,
    skill: str,
) -> Receipt:
    """输入技能名称与项目版本，拒绝未交付技能及所有越阶段操作，记录拒绝原因类别。"""

    def perform(tx: Transaction) -> Receipt:
        project = tx.project(identifier, True)
        if project.revision != revision:
            raise BusinessError(Code.STALE)
        require(tx, project, stage)
        raise UnavailableAction()

    return change(
        db, actor, request, "请求助手", f"项目/{identifier}", [revision, stage, skill], perform
    )


def require(tx: Transaction, project: Project, stage: int) -> None:
    """三种入口共用当前项目快照，前置确认或证据不足则拒绝。"""
    authorize(project.states, stage)
    if stage == 6 and project.states[-1] == Stage.CONFIRMED:
        published(tx, project)
        return
    require_stage(tx, project, stage)
    require_confirmed(tx, project, stage)
    require_book(tx, project.id, project.revision, stage)
    require_layout(tx, project.id, project.revision, stage)
