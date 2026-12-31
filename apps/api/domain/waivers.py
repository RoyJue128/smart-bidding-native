# 终审逐项豁免与正式格式清单。只处理已授权的当次报告，不持有文件或数据库连接。
# 放行只看规则和人工决定，任何建议文本均不能关闭风险。
from dataclasses import replace
from unicodedata import category

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.review import FORMATS, KINDS, CheckSummary, Issue, Notice, Publication, Report

MIN_REASON = 8
MAX_REASON = 2000


def formats(values: tuple[str, ...]) -> tuple[str, ...]:
    """校验用户选择，返回稳定发布顺序。空选、未知或重复格式抛 BAD。"""
    chosen = tuple(name for name in FORMATS if name in values)
    if not chosen or len(chosen) != len(values):
        raise BusinessError(Code.BAD)
    return chosen


def check(state: Report, review: int, issue: str, reason: str, confirmed: bool) -> None:
    """校验本轮未决红黄项、理由和二次确认。非法参数抛 BAD，过期或不可豁免抛 REVIEW。"""
    if (
        confirmed is not True
        or len(reason) > MAX_REASON
        or len("".join(reason.split())) < MIN_REASON
    ):
        raise BusinessError(Code.BAD)
    if any(category(ch).startswith("C") for ch in reason):
        raise BusinessError(Code.BAD)
    if (
        state.status != "ready"
        or review != state.review
        or any(w.issue == issue for w in state.waivers)
    ):
        raise BusinessError(Code.REVIEW)
    item = next((i for i in state.issues if i.id == issue), None)
    if not item or item.kind == "diff" or item.risk not in ("red", "amber"):
        raise BusinessError(Code.REVIEW)


def notices(state: Report) -> tuple[Notice, ...]:
    """按不可删决定顺序绑定本轮风险标题和留痕。失效、重复决定抛 REVIEW。"""
    if not state.review:
        raise BusinessError(Code.REVIEW)
    index = {i.id: i for i in state.issues}
    result: list[Notice] = []
    previous = 0
    base = replace(state, status="ready", waivers=())
    for w in state.waivers:
        check(base, state.review, w.issue, w.reason, True)
        if (
            w.id <= previous
            or not w.alias.strip()
            or not w.at
            or any(n.issue == w.issue for n in result)
        ):
            raise BusinessError(Code.REVIEW)
        previous = w.id
        result.append(Notice(w.issue, index[w.issue].title, w.reason, w.alias, w.at))
    return tuple(result)


def unresolved(item: Issue, waived: set[str]) -> bool:
    """按已核实的决定号集合判断未处理状态，不修改原风险。"""
    return item.risk != "green" and item.id not in waived


def allowed(state: Report) -> bool:
    """根据本次未处理红项和遗留裁决返回能否申请发布，决定异常抛 REVIEW。"""
    waived = {w.issue for w in notices(state)}
    return (
        bool(state.issues)
        and state.status == "ready"
        and not any(
            unresolved(i, waived) and (i.risk == "red" or i.kind in ("deferred", "diff"))
            for i in state.issues
        )
    )


def order(state: Report, review: int, selected: tuple[str, ...]) -> Report:
    """按已授权的报告及格式创建唯一发布意图。过期、重复或未处置时拒绝。"""
    chosen = formats(selected)
    if state.review != review or not allowed(state) or state.snapshot or state.files:
        raise BusinessError(Code.REVIEW)
    return replace(state, formats=chosen, status="exporting", job=None)


def _manifest(state: Report, files: tuple[Publication, ...]) -> None:
    if not state.job or tuple(f.format for f in files) != formats(state.formats):
        raise BusinessError(Code.EXPORT)
    if len({f.artifact.key for f in files}) != len(files) or any(
        f.artifact.size <= 0 for f in files
    ):
        raise BusinessError(Code.EXPORT)


def release(state: Report, files: tuple[Publication, ...]) -> Report:
    """核对全部已选格式并返回待持久化快照，重复发布或缺件抛 EXPORT。"""
    if state.status != "exporting" or state.snapshot or state.files:
        raise BusinessError(Code.EXPORT)
    _manifest(state, files)
    return replace(state, status="published", files=files)


def archived_file(state: Report, snapshot: int) -> Publication:
    """从已发布清单选归档原件，双选优先 PDF；旧快照或缺件抛 EXPORT。"""
    if state.status != "published" or not snapshot or state.snapshot != snapshot:
        raise BusinessError(Code.EXPORT)
    _manifest(state, state.files)
    return state.files[-1]


def counts(state: Report) -> tuple[CheckSummary, ...]:
    """根据本次报告的五检及当前豁免计算计数，红项包含在未处理项内。"""
    waived = {w.issue for w in notices(state)}
    result = []
    for kind in KINDS:
        items = [item for item in state.issues if item.kind == kind]
        pending = [item for item in items if unresolved(item, waived)]
        result.append(
            CheckSummary(
                kind, len(pending), sum(i.risk == "red" for i in pending), len(items) - len(pending)
            )
        )
    return tuple(result)
