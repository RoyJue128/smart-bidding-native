# 统一工作台可公开的故障类别，不携带用户输入。
# HTTP 状态码与展示文案由接入层决定。
from enum import StrEnum


class Code(StrEnum):
    SESSION = "UNAUTHENTICATED"
    DENIED = "FORBIDDEN"
    STALE = "STALE_VERSION"
    AUTHORING = "AUTHORING_CONFLICT"
    MATCH = "MATCH_CONFLICT"
    TENDER = "TENDER_CONFLICT"
    REVIEW = "REVIEW_CONFLICT"
    EXPORT = "EXPORT_CONFLICT"
    LAYOUT = "LAYOUT_CONFLICT"
    STAGE = "STAGE_CONFLICT"
    SIZE = "FILE_TOO_LARGE"
    FORMAT = "UNSUPPORTED_FILE"
    BAD = "INVALID_REQUEST"
    BUSY = "RATE_LIMITED"
    OFFLINE = "SERVICE_UNAVAILABLE"
    LOGIN = "LOGIN_FAILED"
    DUPLICATE = "REQUEST_CONFLICT"
    JOB = "JOB_CONFLICT"


class BusinessError(Exception):
    def __init__(self, code: Code) -> None:
        self.code = code
        super().__init__(code.value)


class SheetError(BusinessError):
    """表格错误只携带行和已知字段，不保存原值。"""

    def __init__(self, row: int, field: str) -> None:
        super().__init__(Code.BAD)
        self.row = row
        self.field = field
