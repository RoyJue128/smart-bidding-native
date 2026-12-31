# 把四种人工动作和阶段确认分开，只有重新核算才能改变原风险。
# 不处理检索、文件或数据库，暂不响应必须保留到终审。
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Decision, Finding

CHOICES = ("added_asset", "referenced_history", "deferred", "manual_note")
MIN_REASON = 8


def validate(item: Finding, choice: Decision) -> None:
    """检查当前缺口和人工选择，无返回，越界引用、无效理由或动作拒绝。"""
    if item.id != choice.finding or item.risk not in {"red", "amber"}:
        raise BusinessError(Code.MATCH)
    if choice.action not in CHOICES or len(choice.reason) > 2000 or "\x00" in choice.reason:
        raise BusinessError(Code.BAD)
    reason = "".join(choice.reason.split())
    if choice.action == "deferred" and len(reason) < MIN_REASON:
        raise BusinessError(Code.BAD)
    if choice.action == "manual_note" and not reason:
        raise BusinessError(Code.BAD)
    kind = {"added_asset": "asset", "referenced_history": "history"}.get(choice.action)
    if kind != (choice.source.kind if choice.source else None):
        raise BusinessError(Code.BAD)


def allowed(items: tuple[Finding, ...], decisions: tuple[Decision, ...]) -> bool:
    """输入本版风险与已校验选择，返回能否推进。超限和缺漏否决不能在此放行。"""
    actions = {d.finding: d.action for d in decisions}
    for item in items:
        if item.risk == "green":
            continue
        if actions.get(item.id) in (None, "added_asset"):
            return False
        if item.risk == "red" and (
            item.rule in {"LIMIT", "OMISSION"} or actions[item.id] != "deferred"
        ):
            return False
    return bool(items)
