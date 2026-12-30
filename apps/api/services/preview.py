# 网页与受控工具共用的预览用例，复核会话并按组织读取、授权、绘制。
# 不解释文档内容，不接触具体文件 SDK，不向工具开放路径或身份构造能力。
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from apps.api.domain.anchors import (
    IDENTIFIER,
    MAX_REVISION,
    Anchor,
    Failure,
    MemberSession,
    PreviewError,
    authorize,
    check_request,
    require_member,
)
from apps.api.domain.ports import PreviewSource

__all__ = [
    "IDENTIFIER",
    "MAX_REVISION",
    "Failure",
    "PreviewError",
    "PreviewResult",
    "PreviewService",
]

PNG_HEADER = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True, slots=True)
class PreviewResult:
    anchor: Anchor
    png: bytes


class PreviewService:
    def __init__(
        self, sessions: Mapping[str, MemberSession], previews: PreviewSource | None
    ) -> None:
        self._sessions = sessions
        self._source = previews

    def ready(self) -> bool:
        """无入参，返回进程及已装配适配器状态，探测故障由接入层转换为不可用。"""
        return self._source is None or self._source.ready()

    def authenticate(self, session_id: str | None) -> MemberSession:
        """用不透明会话索引查询当前有效成员。无服务端记录或已失效抛 PreviewError。"""
        member = self._sessions.get(session_id) if session_id else None
        return require_member(member, datetime.now(UTC))

    def preview(
        self,
        *,
        session_id: str | None,
        project_id: str,
        anchor_id: str,
        revision: int,
        tool: str | None = None,
    ) -> PreviewResult:
        """按受信会话、项目、锚点和版本返回带水印页。非法工具或权限失效抛 PreviewError。"""
        member = self.authenticate(session_id)
        check_request(project_id, anchor_id, revision, tool)
        if self._source is None:
            raise PreviewError(Failure.FORBIDDEN)
        record = self._source.lookup(member.org_id, project_id, anchor_id)
        anchor = authorize(member, project_id, anchor_id, revision, record)
        png = self._source.render(anchor, member.alias)
        if not png.startswith(PNG_HEADER):
            raise PreviewError(Failure.SERVICE_UNAVAILABLE)
        # 文件处理可能较慢，禁止把结果交给已停用或已被重新绑定的会话。
        if self.authenticate(session_id) != member:
            raise PreviewError(Failure.UNAUTHENTICATED)
        return PreviewResult(anchor, png)
