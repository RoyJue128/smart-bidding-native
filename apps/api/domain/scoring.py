# 按确认的合同版本、签订日、电压、业务范围和关键页判断业绩。
# 不接受人工打分或材料自述的合格标签，同一合同仅占一个名额。
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry, Rules
from apps.api.domain.matches import Material

MINIMUM_COUNT = 2
MINIMUM_KV = 35
START = date(2023, 1, 1)
BASE = Decimal("1")
INCREMENT = Decimal("0.5")
MAXIMUM = Decimal("5")
PURPOSES = (
    "certificate",
    "contract",
    "catalog",
    "screenshot",
    "commitment",
    "compatLetter",
    "compatProof",
)
_MARKS = {
    "certificate": r"电磁兼容|17626",
    "catalog": r"目录|数据库",
    "screenshot": r"截图|截屏",
    "commitment": r"信创.*承诺|目录.*承诺|自主可控.*承诺",
    "compatLetter": r"兼容.*承诺|监控.*承诺",
    "compatProof": r"兼容.*(证明|测试|报告)|监控.*测试",
}


@dataclass(frozen=True)
class Performance:
    valid: tuple[str, ...]
    rejected: tuple[str, ...]
    pending: tuple[str, ...]
    missing: tuple[str, ...]
    score: str


def fields(entry: Entry) -> dict[str, str]:
    """按已复核资料提取字段，不修改原内容，不含推测值。"""
    return {f.name: f.value.strip() for f in entry.fields}


def check_material(item: Material, entry: Entry) -> None:
    """校验本版材料和已复核补录字段。版本、类型或授权不符时拒绝。"""
    if (item.id, item.revision) != (entry.id, entry.revision) or entry.status != "ready":
        raise BusinessError(Code.STALE)
    if entry.kind != "asset" or item.purpose not in PURPOSES or entry.pages < 1:
        raise BusinessError(Code.BAD)
    if item.purpose == "contract":
        if entry.category != "contract" or not fields(entry).get("code"):
            raise BusinessError(Code.BAD)
        if not re.fullmatch("[1-9][0-9]{0,4}", item.voltage_kv) or not item.scope.strip():
            raise BusinessError(Code.BAD)
        try:
            if date.fromisoformat(item.signed_date).isoformat() != item.signed_date:
                raise BusinessError(Code.BAD)
        except ValueError:
            raise BusinessError(Code.BAD) from None
        return
    if item.scope or item.voltage_kv or item.signed_date:
        raise BusinessError(Code.BAD)
    categories = (
        ("company", "qualification")
        if item.purpose == "certificate"
        else ("product", "template", "qualification")
    )
    if entry.category not in categories:
        raise BusinessError(Code.BAD)


def supports(item: Material, entry: Entry) -> bool:
    """按证据用途核对可追溯材料线索，明确否定和缺证不得判为具备。"""
    text = " ".join((entry.title, *fields(entry).values()))
    return bool(
        re.search(_MARKS[item.purpose], text)
        and not re.search(
            r"未入|未列|未提供|缺少|未签|不兼容|未通过|缺失|不在目录|无截图|无证明|不符合|无承诺|未承诺",
            text,
        )
    )


def _assess(
    item: Material, entry: Entry, end: date | None, rules: Rules
) -> tuple[str, tuple[str, ...]]:
    check_material(item, entry)
    signed = date.fromisoformat(item.signed_date)
    if signed < START or (end and signed > end):
        return "reject", ("period",)
    if int(item.voltage_kv) < MINIMUM_KV:
        return "reject", ("voltage",)
    if not re.search("固定机场|移动机场|机巢|无人机.*巡检|巡检系统", item.scope) or re.search(
        "仅服务|非销售|人工巡检|非无人机|仅维修|租赁服务", item.scope
    ):
        return "reject", ("scope",)
    # 主样本明确要求三页，配置只能加严，不能取消招标要求。
    required = dict.fromkeys((*rules.required_contract_pages, "stamp", "date", "scope"))
    values = fields(entry)
    absent = tuple(k for k in required if not values.get(k))
    if absent or not end:
        return "pending", absent or ("period",)
    return "valid", ()


def performance(
    materials: tuple[Material, ...], entries: dict[int, Entry], end: date | None, rules: Rules
) -> Performance:
    """按当前材料、截止日和规则返回去重有效项、剔除项、待核项及分数。无效输入抛业务异常。"""
    results: dict[str, tuple[str, tuple[str, ...]]] = {}
    for item in materials:
        if item.purpose != "contract":
            continue
        entry = entries[item.id]
        result = _assess(item, entry, end, rules)
        code = fields(entry)["code"].upper()
        if results.get(code, result) != result:
            result = ("pending", ("contract",))
        results[code] = result
    valid = tuple(k for k, v in results.items() if v[0] == "valid")
    rejected = tuple(k for k, v in results.items() if v[0] == "reject")
    pending = tuple(k for k, v in results.items() if v[0] == "pending")
    absent = tuple(
        dict.fromkeys(x for status, keys in results.values() if status != "valid" for x in keys)
    )
    extras = len(valid) - MINIMUM_COUNT
    score = min(MAXIMUM, BASE + INCREMENT * extras) if extras >= 0 else Decimal(0)
    return Performance(valid, rejected, pending, absent, format(score, ".2f"))
