# 只向受限台账函数传递枚举与定位数字。不会保存请求、模型内容或会话凭据。
# 由调用方用原主体独立提交发起和终态，未提交成功不得发送或采用结果。
import re
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import ASK, MODELS
from apps.api.repositories.core import Scoped

_MAX_ID = (1 << 63) - 1
_POSITIVE = r"([1-9][0-9]{0,18})"
_OPTIONAL = r"(0|[1-9][0-9]{0,18})"
_SEGMENT = re.compile(
    rf"v{_POSITIVE}:s([1-6]):j{_OPTIONAL}:l{_OPTIONAL}:d{_OPTIONAL}:p{_POSITIVE}:b{_POSITIVE}"
)
_SKILLS = {
    ASK,
    "tender-clause-extract",
    "gap-remediation-advisor",
    "deviation-table-draft",
    "outline-planner",
    "section-draft-writer",
    "consistency-and-placeholder-scan",
    "supervisor-review-brief",
}
_STATUSES = {"started", "succeeded", "failed", "rejected", "timeout"}
_FAILURES = (Code.DENIED, Code.STALE, Code.STAGE, Code.JOB, Code.BUSY, Code.DUPLICATE, Code.OFFLINE)


def _coordinates(segment: str) -> tuple[int, ...]:
    found = _SEGMENT.fullmatch(segment) if type(segment) is str else None
    if not found:
        raise BusinessError(Code.DENIED)
    values = tuple(map(int, found.groups()))
    if max(values) > _MAX_ID:
        raise BusinessError(Code.DENIED)
    return values


class OutboundStore(Scoped):
    def outbound(
        self,
        request: UUID,
        project: int,
        skill: str,
        segment: str,
        status: str,
        model: str | None = None,
    ) -> None:
        """按调用号、项目、用途、定位、状态及冻结型号追加事件，无返回。非法、离线、占用或失效时拒绝。"""
        if not isinstance(request, UUID) or type(project) is not int or not 0 < project <= _MAX_ID:
            raise BusinessError(Code.DENIED)
        if type(skill) is not str or skill not in _SKILLS:
            raise BusinessError(Code.DENIED)
        if type(status) is not str or status not in _STATUSES:
            raise BusinessError(Code.DENIED)
        if type(model) is not str or model not in MODELS:
            raise BusinessError(Code.DENIED)
        row = self.conn.execute(
            """select private.append_outbound(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (request, project, skill, *_coordinates(segment), status, model),
        ).fetchone()
        if row != ("ok",):
            reason = next((c for c in _FAILURES if row == (c.value,)), Code.OFFLINE)
            raise BusinessError(reason)
