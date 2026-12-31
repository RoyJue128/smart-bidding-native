# 仅将同一扫描的五类匿名计数整理为本机简报，校验结构和篇幅。
# 来源、授权与版本由服务端绑定，不读取文档或历史实体，不参与确认、豁免或放行。
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.review import KINDS, CheckSummary

_MAX_CHARS = 1200
_LABELS = {
    "redlines": "废标红项",
    "placeholders": "待补充标记",
    "consistency": "三大致命雷区",
    "deferred": "暂不响应遗留",
    "diff": "正文差异复验",
}


def _validate(checks: tuple[CheckSummary, ...]) -> None:
    if type(checks) is not tuple or len(checks) != len(KINDS):
        raise BusinessError(Code.BAD)
    for expected, item in zip(KINDS, checks, strict=True):
        if type(item) is not CheckSummary or type(item.kind) is not str or item.kind != expected:
            raise BusinessError(Code.BAD)
        counts = (item.open, item.red, item.closed)
        if any(type(value) is not int or value < 0 for value in counts) or item.red > item.open:
            raise BusinessError(Code.BAD)


def _counts(pending: int, red: int, closed: int) -> str:
    # 超大整数可能在转换成十进制时触发解释器上限。拒绝整份输入，不截断统计。
    try:
        return f"待处理 {pending} 项，其中高风险 {red} 项。已闭环 {closed} 项。"
    except ValueError:
        raise BusinessError(Code.BAD) from None


class OfflineReviewer:
    def brief(self, checks: tuple[CheckSummary, ...]) -> str:
        """输入按 KINDS 排列的五检计数，返回一页扫描快照。结构、计数或篇幅无效抛 BAD。"""
        _validate(checks)
        total = _counts(
            sum(item.open for item in checks),
            sum(item.red for item in checks),
            sum(item.closed for item in checks),
        )
        lines = ["终审简报（本机规则 · 扫描快照）", f"本次五检共{total}"]
        for item in checks:
            lines.append(f"{_LABELS[item.kind]} · {_counts(item.open, item.red, item.closed)}")
        lines.extend(
            (
                "当前处置进度以问题清单为准。请人工核对原文和证据范围，尤其是可供比对的历史名称。",
                "AI 建议，请以原文和规则校验为准。",
            )
        )
        result = "\n".join(lines)
        if len(result) > _MAX_CHARS:
            raise BusinessError(Code.BAD)
        return result
