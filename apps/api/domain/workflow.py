# 六阶段的前置条件、人工确认与变更传播，供页面和助手共用。
# 只处理已验证身份及不可变状态快照，不读数据库或外部服务。
import re
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from apps.api.domain.errors import BusinessError, Code

STAGES = 6
OBJECT_KEY = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True)
class Actor:
    uid: UUID
    org: int
    alias: str


class Stage(StrEnum):
    LOCKED = "locked"
    OPEN = "not_started"
    ACTIVE = "in_progress"
    CONFIRMED = "confirmed"
    REVIEW = "needs_review"


type States = tuple[Stage, ...]


def check_object(actor: Actor, org: int, key: str) -> None:
    """校验成员与元数据的组织及对象路径。匹配时无返回，越权或非法路径抛 DENIED。"""
    prefix = f"orgs/{actor.org}/"
    if type(org) is not int or org <= 0 or org != actor.org or not isinstance(key, str):
        raise BusinessError(Code.DENIED)
    if not key.startswith(prefix) or not OBJECT_KEY.fullmatch(key[len(prefix) :]):
        raise BusinessError(Code.DENIED)


def authorize(states: States, number: int) -> None:
    """按完整状态和阶段序号检查可见性，无返回。未就绪、越级或状态不完整抛 STAGE。"""
    if type(number) is not int or not 1 <= number <= STAGES:
        raise BusinessError(Code.STAGE)
    if len(states) != STAGES or not all(isinstance(item, Stage) for item in states):
        raise BusinessError(Code.STAGE)
    if states[number - 1] is Stage.LOCKED or any(
        s is not Stage.CONFIRMED for s in states[: number - 1]
    ):
        raise BusinessError(Code.STAGE)


def start(states: States, number: int, *, human: bool) -> States:
    """输入阶段快照和人工开始动作，返回进行中状态。未放行或重复开始抛 STAGE。"""
    authorize(states, number)
    if human is not True or states[number - 1] not in {Stage.OPEN, Stage.REVIEW}:
        raise BusinessError(Code.STAGE)
    return (*states[: number - 1], Stage.ACTIVE, *states[number:])


def advance(
    states: States, number: int, *, human: bool, ready: bool, published: bool = False
) -> States:
    """输入前置验证和人工确认，返回下一版六阶段。未获放行或未发布的终审抛 STAGE。"""
    authorize(states, number)
    if states[number - 1] is not Stage.ACTIVE or human is not True or ready is not True:
        raise BusinessError(Code.STAGE)
    if number == STAGES and published is not True:
        raise BusinessError(Code.STAGE)
    result = list(states)
    result[number - 1] = Stage.CONFIRMED
    if number < STAGES and result[number] == Stage.LOCKED:
        result[number] = Stage.OPEN
    return tuple(result)


def reopen(states: States, number: int) -> States:
    """输入变更阶段，返回重开和待复核状态。无前置权限时抛 STAGE。"""
    authorize(states, number)
    if states[number - 1] not in {Stage.ACTIVE, Stage.CONFIRMED}:
        raise BusinessError(Code.STAGE)
    touched = {Stage.CONFIRMED, Stage.ACTIVE, Stage.REVIEW}
    tail = tuple(Stage.REVIEW if item in touched else Stage.LOCKED for item in states[number:])
    return (*states[: number - 1], Stage.ACTIVE, *tail)


def after_change(before: States, number: int, ordinary: States, *, changed: bool) -> States:
    """按原阶段及事实差异修正写入状态。仅已确认阶段实质变化时全下游待核，越级抛 STAGE。"""
    if type(number) is not int or not 1 <= number <= STAGES:
        raise BusinessError(Code.STAGE)
    if (
        len(before) != STAGES
        or len(ordinary) != STAGES
        or before[: number - 1] != ordinary[: number - 1]
    ):
        raise BusinessError(Code.STAGE)
    if not changed or before[number - 1] != Stage.CONFIRMED:
        return ordinary
    authorize(before, number)
    if ordinary[number - 1] not in (Stage.ACTIVE, Stage.REVIEW):
        raise BusinessError(Code.STAGE)
    return (*ordinary[:number], *(Stage.REVIEW for _ in before[number:]))
