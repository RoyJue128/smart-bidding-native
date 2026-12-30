# 维护两个只读接口的响应结构及可公开错误文案。
# 不向客户端转发框架校验上下文、异常原文或会话信息。
from base64 import b64encode
from typing import Literal

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from apps.api.services.preview import IDENTIFIER, MAX_REVISION, Failure, PreviewResult

ID_PATTERN = f"^{IDENTIFIER.pattern}$"
ERROR_MESSAGES = {
    Failure.UNAUTHENTICATED: (401, "登录已失效，请重新登录。"),
    Failure.FORBIDDEN: (403, "无权查看此页，请联系项目负责人。"),
    Failure.STALE_VERSION: (409, "项目已有更新，请刷新后核对改动。"),
    Failure.STAGE_CONFLICT: (409, "当前阶段暂不能预览，请核对上一步的确认状态。"),
    Failure.INVALID_REQUEST: (422, "预览参数有误，请从条款重新打开。"),
    Failure.SERVICE_UNAVAILABLE: (503, "服务暂不可用，请稍后重试。"),
}


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Health(Payload):
    status: Literal["ok"] = "ok"


class BoundingBox(Payload):
    x0: float = Field(ge=0, le=1)
    y0: float = Field(ge=0, le=1)
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)


class WatermarkedPage(Payload):
    anchor_id: str = Field(serialization_alias="anchorId", pattern=ID_PATTERN)
    revision: int = Field(ge=1, le=MAX_REVISION)
    page: int = Field(ge=1)
    bbox: BoundingBox
    image_base64: str = Field(serialization_alias="imageBase64", pattern="^iVBORw0KGgo")

    @classmethod
    def from_result(cls, result: PreviewResult) -> "WatermarkedPage":
        """将授权结果转换为契约规定的五个字段。无业务异常，校验失败禁止回传。"""
        anchor = result.anchor
        box = anchor.bbox
        return cls(
            anchor_id=anchor.anchor_id,
            revision=anchor.revision,
            page=anchor.page,
            bbox=BoundingBox(x0=box.x0, y0=box.y0, x1=box.x1, y1=box.y1),
            image_base64=b64encode(result.png).decode("ascii"),
        )


class ErrorDetail(Payload):
    field: Literal["id", "anchorId", "revision"] | None = None


class ErrorResponse(Payload):
    code: Failure
    message: str
    detail: ErrorDetail


def error_response(
    code: Failure, field: Literal["id", "anchorId", "revision"] | None = None
) -> JSONResponse:
    """根据业务错误和公开字段位置返回脱敏 JSON，无业务异常。"""
    status, message = ERROR_MESSAGES[code]
    payload = ErrorResponse(code=code, message=message, detail=ErrorDetail(field=field))
    return JSONResponse(payload.model_dump(mode="json", exclude_none=True), status_code=status)
