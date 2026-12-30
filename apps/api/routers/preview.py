# 处理同源会话和只读预览入参，调用共用的预览用例。
# 不从请求构造成员，不接受调用方传来的组织、页码、阶段和存储定位。
import re
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.security import APIKeyCookie

from apps.api.routers.schemas import ID_PATTERN, ErrorResponse, WatermarkedPage
from apps.api.services.preview import MAX_REVISION, Failure, PreviewError, PreviewService

router = APIRouter()
SESSION_COOKIE = APIKeyCookie(name="session", scheme_name="MemberSession", auto_error=False)
PARAMETER_NAMES = {"anchorId", "revision"}
REVISION_PATTERN = re.compile(r"[1-9][0-9]{0,9}")
ERRORS = {401, 403, 409, 422, 503}


def _check_origin(request: Request, origin: str) -> None:
    headers = request.headers
    if len(headers.getlist("host")) != 1 or f"{request.url.scheme}://{headers['host']}" != origin:
        raise PreviewError(Failure.FORBIDDEN)
    if "origin" in headers and headers.getlist("origin") != [origin]:
        raise PreviewError(Failure.FORBIDDEN)
    # 从地址栏首次打开页面时浏览器会发送 none，预览请求只接受同源调用。
    sites = headers.getlist("sec-fetch-site")
    direct = request.url.path == "/" and headers.get("sec-fetch-mode") == "navigate"
    if sites and sites != ["same-origin"] and not (direct and sites == ["none"]):
        raise PreviewError(Failure.FORBIDDEN)
    for ref in headers.getlist("referer"):
        location = urlsplit(ref)
        if f"{location.scheme}://{location.netloc}" != origin:
            raise PreviewError(Failure.FORBIDDEN)


async def authenticate(request: Request, origin: str, service: PreviewService) -> str:
    """校验本次请求和受信来源，返回会话索引。无有效会话或来源不符抛 PreviewError。"""
    session_id = await SESSION_COOKIE(request)
    if not session_id or len(request.headers.getlist("cookie")) != 1:
        raise PreviewError(Failure.UNAUTHENTICATED)
    cookies = request.headers["cookie"].split(";")
    if sum(item.partition("=")[0].strip() == "session" for item in cookies) != 1:
        raise PreviewError(Failure.UNAUTHENTICATED)
    service.authenticate(session_id)
    _check_origin(request, origin)
    return session_id


@router.get(
    "/api/projects/{id}/previews",
    operation_id="getPreview",
    responses={status: {"model": ErrorResponse} for status in ERRORS},
    dependencies=[Depends(SESSION_COOKIE)],
)
def preview(
    request: Request,
    project_id: Annotated[str, Path(alias="id", pattern=ID_PATTERN)],
    anchor_id: Annotated[str, Query(alias="anchorId", pattern=ID_PATTERN)],
    revision: Annotated[int, Query(ge=1, le=MAX_REVISION)],
) -> WatermarkedPage:
    """接收已鉴权的项目、锚点与期望版本，返回水印页。参数或授权不符抛 PreviewError。"""
    query = request.query_params
    if set(query) != PARAMETER_NAMES or len(query.multi_items()) != len(PARAMETER_NAMES):
        raise PreviewError(Failure.INVALID_REQUEST)
    if not REVISION_PATTERN.fullmatch(query["revision"]):
        raise PreviewError(Failure.INVALID_REQUEST)
    service: PreviewService = request.app.state.preview_service
    result = service.preview(
        session_id=request.state.session_id,
        project_id=project_id,
        anchor_id=anchor_id,
        revision=revision,
    )
    return WatermarkedPage.from_result(result)
