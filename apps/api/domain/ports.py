# 定义编排层取得授权定位和已加水印页面的端口。
# 不携带文件路径、账户凭据、HTTP 类型和文档 SDK。
from typing import Protocol

from apps.api.domain.anchors import Anchor


class PreviewSource(Protocol):
    def lookup(self, org_id: str, project_id: str, anchor_id: str) -> Anchor | None:
        """按组织、项目、锚点查询定位，不可见返回空，读取故障抛 PreviewError。"""
        ...

    def render(self, anchor: Anchor, alias: str) -> bytes:
        """以已授权定位和会话别名返回带水印 PNG，无法安全绘制时抛 PreviewError。"""
        ...

    def ready(self) -> bool:
        """无入参，返回服务就绪状态，探测失败抛 PreviewError。"""
        ...
