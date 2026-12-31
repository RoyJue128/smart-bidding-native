# 只在同一项目版本的补遗差异全部明确后切换快照。
# 记录人工选择，保留无关条款的确认和既有版本。
from dataclasses import replace
from uuid import UUID

from apps.api.domain.changes import apply_changes, resolve
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database, Receipt, Transaction
from apps.api.domain.tenders import Delta, Tender
from apps.api.domain.workflow import Actor, Stage, States, authorize, reopen
from apps.api.services.audit import change
from apps.api.services.tender_state import port, save_result, snapshot


def finalize(state: Tender, states: States, changes: tuple[Delta, ...]) -> tuple[Tender, States]:
    """按已核对的补遗生成新版及受影响阶段。待核时保留旧版，非法动作抛业务异常。"""
    authorize(states, 1)
    clauses = apply_changes(state.clauses, changes)
    pending = any(item.action == "uncertain" for item in changes)
    if clauses != state.clauses and states[0] in {Stage.ACTIVE, Stage.CONFIRMED}:
        states = reopen(states, 1)
    status = "review_delta" if pending else "ready"
    return replace(state, status=status, clauses=clauses, changes=changes), states


def resolve_change(
    db: Database,
    actor: Actor,
    project: int,
    request: UUID,
    revision: int,
    anchor: str,
    action: str,
    target: str | None,
) -> Receipt:
    """按当前项目的补遗锚点和人工动作更新差异，返回新版号。旧版或目标不明拒绝。"""

    def perform(unit: Transaction) -> Receipt:
        tx = port(unit)
        current, state = snapshot(tx, project, revision)
        if state.status != "review_delta":
            raise BusinessError(Code.TENDER)
        changes = resolve(state.clauses, state.changes, anchor, action, target)
        result, states = finalize(replace(state, revision=revision + 1), current.states, changes)
        save_result(tx, current, state, result, states)
        tx.record_review(project, result.revision, request, anchor, action)
        return {"id": project, "revision": result.revision}

    return change(
        db,
        actor,
        request,
        "核对补遗",
        f"项目/{project}",
        [revision, anchor, action, target],
        perform,
    )
