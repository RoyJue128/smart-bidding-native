# 预览会话、项目归属、阶段和锚点的确定性规则。
# 不读取时钟、文件、网络或 HTTP 请求，时间和授权记录由用例传入。
import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

MAX_REVISION = 2_147_483_647
FIRST_STAGE = 1
FINAL_STAGE = 6
PREVIEW_TOOL = "preview"
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,7}")


class Failure(StrEnum):
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    STALE_VERSION = "STALE_VERSION"
    STAGE_CONFLICT = "STAGE_CONFLICT"
    INVALID_REQUEST = "INVALID_REQUEST"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"


class PreviewError(Exception):
    def __init__(self, code: Failure) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class MemberSession:
    org_id: str
    alias: str
    expires_at: datetime
    active: bool = True


@dataclass(frozen=True, slots=True)
class Project:
    org_id: str
    project_id: str
    revision: int
    stage: int
    confirmed_through: int


@dataclass(frozen=True, slots=True)
class BoundingBox:
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True, slots=True)
class Anchor:
    project: Project
    anchor_id: str
    revision: int
    page: int
    bbox: BoundingBox


def require_member(member: MemberSession | None, now: datetime) -> MemberSession:
    """传入服务端成员记录和当前时间，返回有效成员，缺失或过期抛 PreviewError。"""
    if member is None or member.active is not True or member.expires_at.utcoffset() is None:
        raise PreviewError(Failure.UNAUTHENTICATED)
    if member.expires_at <= now or not IDENTIFIER.fullmatch(member.org_id):
        raise PreviewError(Failure.UNAUTHENTICATED)
    if not ALIAS.fullmatch(member.alias):
        raise PreviewError(Failure.UNAUTHENTICATED)
    return member


def check_request(project_id: str, anchor_id: str, revision: int, tool: str | None) -> None:
    """校验页面或受控工具传来的标识和版本。通过无返回，越权或非法值抛 PreviewError。"""
    if tool is not None and tool != PREVIEW_TOOL:
        raise PreviewError(Failure.FORBIDDEN)
    if not IDENTIFIER.fullmatch(project_id) or not IDENTIFIER.fullmatch(anchor_id):
        raise PreviewError(Failure.INVALID_REQUEST)
    if type(revision) is not int or not 1 <= revision <= MAX_REVISION:
        raise PreviewError(Failure.INVALID_REQUEST)


def authorize(
    member: MemberSession, project_id: str, anchor_id: str, revision: int, anchor: Anchor | None
) -> Anchor:
    """输入成员、请求范围与查得的锚点，返回获准定位，归属、阶段或版本不符抛 PreviewError。"""
    if anchor is None or anchor.anchor_id != anchor_id:
        raise PreviewError(Failure.FORBIDDEN)
    project = anchor.project
    if project.org_id != member.org_id or project.project_id != project_id:
        raise PreviewError(Failure.FORBIDDEN)
    if project.revision != revision or anchor.revision != revision:
        raise PreviewError(Failure.STALE_VERSION)
    # 当前阶段可以回看原文，但尚未确认上一步时禁止提前进入下一阶段。
    if not FIRST_STAGE <= project.stage <= FINAL_STAGE:
        raise PreviewError(Failure.STAGE_CONFLICT)
    if not project.stage - 1 <= project.confirmed_through <= project.stage:
        raise PreviewError(Failure.STAGE_CONFLICT)
    box = anchor.bbox
    if anchor.page < 1 or not (0 <= box.x0 < box.x1 <= 1 and 0 <= box.y0 < box.y1 <= 1):
        raise PreviewError(Failure.SERVICE_UNAVAILABLE)
    return anchor
