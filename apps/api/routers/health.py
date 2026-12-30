# 只开放进程健康探针，按服务就绪结果返回最少信息。
# 不回显版本、部署参数、文件状态或底层异常。
from fastapi import APIRouter, Request

from apps.api.routers.schemas import ErrorResponse, Health
from apps.api.services.preview import Failure, PreviewError, PreviewService

router = APIRouter()


@router.get("/health", operation_id="getHealth", responses={503: {"model": ErrorResponse}})
def health(request: Request) -> Health:
    """读取当前应用就绪探针，返回健康状态。不可用抛 PreviewError，统一映射到 503。"""
    service: PreviewService = request.app.state.preview_service
    if not service.ready():
        raise PreviewError(Failure.SERVICE_UNAVAILABLE)
    return Health()
