# 系统归档只能由已授权的内部定稿流程传入项目及成品。
# 网页历史上传固定为本地来源，此模块不暴露测试路由或实现终审。
from uuid import UUID

from apps.api.domain.library import Entry, Storage
from apps.api.domain.records import Database, Receipt
from apps.api.domain.workflow import Actor
from apps.api.services.library import ingest
from apps.api.services.uploads import PDF, validate


def archive(
    db: Database,
    actor: Actor,
    storage: Storage,
    request: UUID,
    project: int,
    title: str,
    content: bytes,
    mime: str,
    *,
    bid_code: str = "",
    submitted_at: str | None = None,
    outcome: str = "submitted",
) -> Receipt:
    """输入同组织已定稿成品和项目号，返回归档项及任务号。无权、重复或格式无效拒绝。"""
    name = "final.pdf" if mime == PDF else "final.docx"
    validate(name, mime, content, history=True)
    item = Entry(
        "history",
        title,
        mime,
        source="system_archive",
        project=project,
        outcome=outcome,
        bid_code=bid_code,
        submitted_at=submitted_at,
    )
    return ingest(db, actor, storage, request, item, content)
