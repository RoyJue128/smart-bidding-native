# 类型化接入层上下文，统一接收装配入口验证过的会话与依赖。
# 不从任何请求参数读取组织、成员、角色或会话有效期。
from typing import Annotated
from uuid import UUID

from fastapi import Path, Request
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from apps.api.services.access import Actor, Database
from apps.api.services.author_tasks import Tools as AuthorTools
from apps.api.services.catalog import Tools
from apps.api.services.layout_tasks import Tools as LayoutTools
from apps.api.services.match_tasks import Tools as MatchTools
from apps.api.services.outbound import Online
from apps.api.services.review_files import Tools as ReviewTools
from apps.api.services.screening import Screening
from apps.api.services.sessions import Session, Sessions
from apps.api.services.tender_state import Inputs


def _positive(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value.isascii()
        or not value.isdecimal()
        or value.startswith("0")
    ):
        raise ValueError("请使用正整数代号。")
    return value


Identifier = Annotated[int, Path(ge=1, le=9007199254740991), BeforeValidator(_positive)]
Number = Annotated[int, Path(ge=1, le=6), BeforeValidator(_positive)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Create(Body):
    requestId: UUID


class Write(Create):
    revision: int = Field(ge=0, le=9007199254740991, strict=True)


class Context:
    def __init__(self, request: Request) -> None:
        self.db: Database = request.app.state.database
        self.session: Session = request.state.session
        self.tools = Tools(
            request.app.state.storage, request.app.state.documents, request.app.state.embedder
        )
        state = request.app.state
        self.screening: Screening | None = getattr(state, "screening", None)
        self.online: Online | None = state.online
        self.default_model: str = state.default_model
        self.rendering = LayoutTools(state.storage, state.renderer)
        self.reviewing = ReviewTools(
            state.storage,
            state.renderer,
            state.author,
            state.reviewer,
            state.finalizer,
            self.online,
            self.screening,
        )
        self.writing = AuthorTools(state.author, state.embedder, self.online, self.screening)
        self.matching = MatchTools(
            state.embedder, state.advisor, state.sheets, self.online, self.screening
        )
        self.tenders = Inputs(
            state.storage,
            state.documents,
            state.splitter,
            state.extractor,
            self.online,
            self.screening,
        )
        self.actor: Actor = self.session.actor
        self.sessions: Sessions = request.app.state.sessions
