# 只将工作台业务枚举映射为中文提示及公开状态码。
# 框架错误、SQL、第三方响应及用户输入均不回传。
from fastapi import Request, Response
from fastapi.responses import JSONResponse

from apps.api.services.access import BusinessError, Code
from apps.api.services.match_types import SheetError
from apps.api.services.outbound import (
    AccountingError,
    ModelError,
    SettingsChanged,
    UnsafeInput,
    failure_message,
)

MODEL_MESSAGES = {
    Code.BUSY: "模型调用频率已达上限，请稍后重试。",
    Code.OFFLINE: "模型服务暂不可用，请稍后重试或联系管理员检查 DEEPSEEK_MODEL。",
    Code.BAD: "问题或模型回复未通过安全校验，请使用简短的业务问题重试。",
}
LEDGER_MESSAGES = {
    Code.BUSY: "已有模型请求尚未完成，请稍后重试或联系管理员核对外发台账。",
    Code.OFFLINE: "外发记录未能确认，请联系管理员核对台账后重试。",
}

SHEET_FIELDS = (
    "header",
    "row",
    "itemName",
    "qty",
    "unitPriceWan",
    "role",
    "key",
    "value",
    "omittedWan",
    "roundingAccepted",
)
SHEET_MESSAGE = "请核对表格中的行和字段后重新提交。"

MESSAGES = {
    Code.AUTHORING: (409, "大纲或正文尚未就绪，请核对来源、覆盖率和章节确认状态。"),
    Code.MATCH: (409, "匹配依据已变化或仍有未处理项，请重新核算并复核。"),
    Code.SESSION: (401, "登录已失效，请重新登录。"),
    Code.LOGIN: (401, "登录失败，账号或密码不正确。请核对后重试，或联系管理员重置密码。"),
    Code.DENIED: (403, "当前账号无权执行此操作，请核对项目归属或联系管理员。"),
    Code.STALE: (409, "项目已有更新，请刷新后核对改动。"),
    Code.TENDER: (409, "招标文件或复核状态已变化，请刷新并核对标包、开标时间和待确认项。"),
    Code.REVIEW: (409, "终审依据已变化或风险未处理，请核对并重新审查。"),
    Code.EXPORT: (409, "正式成品尚未就绪或校验未通过，请检查任务和文件。"),
    Code.LAYOUT: (409, "排版或复验证明未通过，请核对差异、附件和格式后重新排版。"),
    Code.STAGE: (409, "当前阶段尚未开放，请先完成前置步骤。"),
    Code.JOB: (409, "任务已变化，请刷新后核对进度。"),
    Code.DUPLICATE: (409, "提交内容已变化，请刷新后重新提交。"),
    Code.SIZE: (413, "文件过大，请将文档控制在 50 MB 以内，图片控制在 20 MB 以内。"),
    Code.FORMAT: (415, "文件格式不符，请核对文件类型和内容后重试。"),
    Code.BAD: (422, "提交内容不完整或格式有误，请核对后重试。"),
    Code.BUSY: (429, "尝试次数过多，请稍后重新登录。"),
    Code.OFFLINE: (503, "服务暂不可用，请稍后重试。"),
}


def problem(code: Code) -> Response:
    """将业务码封装成固定三个字段的错误响应，无用户输入或异常原文。"""
    status, message = MESSAGES[code]
    return JSONResponse({"code": code, "message": message, "detail": {}}, status_code=status)


async def reject(request: Request, error: Exception) -> Response:
    """将校验失败或业务异常转成脱敏响应，不保留异常上下文。"""
    if isinstance(error, (UnsafeInput, SettingsChanged)):
        return JSONResponse(
            {"code": error.code, "message": failure_message(error), "detail": {}},
            status_code=MESSAGES[error.code][0],
        )
    if isinstance(error, (ModelError, AccountingError)):
        messages = MODEL_MESSAGES if isinstance(error, ModelError) else LEDGER_MESSAGES
        status, default = MESSAGES[error.code]
        return JSONResponse(
            {"code": error.code, "message": messages.get(error.code, default), "detail": {}},
            status_code=status,
        )
    if (
        isinstance(error, SheetError)
        and type(error.row) is int
        and 1 <= error.row <= 1002
        and error.field in SHEET_FIELDS
    ):
        detail = {"row": error.row, "field": error.field}
        return JSONResponse(
            {"code": Code.BAD, "message": SHEET_MESSAGE, "detail": detail}, status_code=422
        )
    return problem(error.code if isinstance(error, BusinessError) else Code.BAD)
