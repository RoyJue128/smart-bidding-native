# 按组织读取和提交四类规则，资料风险根据最新规则实时计算。
# 不允许编辑公式或对尚未进入材料匹配的项目写入虚假结果。
from dataclasses import asdict, replace
from uuid import UUID

from apps.api.domain.contracts import check_rules
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Rules as Rules
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.workflow import Actor
from apps.api.services.audit import change, scoped
from apps.api.services.catalog import library
from apps.api.services.matching import refresh


def current(db: Database, actor: Actor) -> Rules:
    """输入有效成员，返回当前规则版本和参数。无权或参数损坏抛业务异常。"""
    with scoped(db, actor) as tx:
        result = library(tx).rules()
        check_rules(result)
        return result


def save(db: Database, actor: Actor, request: UUID, rules: Rules) -> Receipt:
    """按请求号和预期版本追加组织规则，返回新版本。非法参数或版本冲突拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        tx = library(unit)
        check_rules(rules)
        if tx.rules(True).revision != rules.revision:
            raise BusinessError(Code.STALE)
        updated = replace(rules, revision=rules.revision + 1)
        tx.save_rules(updated)
        refresh(unit, request, updated.revision)
        return {"revision": updated.revision}

    return change(db, actor, request, "更新校验规则", "设置/规则", asdict(rules), perform)
