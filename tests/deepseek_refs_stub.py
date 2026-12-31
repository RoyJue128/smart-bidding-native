"""回环隐私检查的来源记录，仅短标记检查可使用。完整身份值始终核对原包。"""

import json
import re
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Literal
from unittest.mock import patch
from uuid import UUID

from apps.api.clients import deepseek_extract
from apps.api.clients.deepseek_wire import decode
from apps.api.domain.errors import BusinessError

type Issued = deque[str]
type Fragment = Literal["0472", "0000"]


@contextmanager
def issued_refs() -> Iterator[Issued]:
    """在抽取器生成引用时旁记实际返回值，不改变随机源，不采集业务字段。"""
    original: Callable[[], UUID] = vars(deepseek_extract)["uuid4"]
    pending: Issued = deque()

    def observe() -> UUID:
        value = original()
        pending.append(value.hex)
        return value

    with patch.object(deepseek_extract, "uuid4", observe):
        yield pending
    assert len(pending) == 0


def _match(user: dict[str, object], pending: Issued, fragment: Fragment) -> bool:
    data = user.get("data")
    if user.get("skill") != "tender-clause-extract" or not isinstance(data, dict):
        return False
    facts = data.get("facts")
    if not isinstance(facts, list) or not facts:
        return False
    # 抽取器可能预生成下一批首项。按行消费，不能整批清空或按集合匹配。
    for fact in facts:
        if not isinstance(fact, dict) or not pending or fact.get("ref") != pending.popleft():
            return False
        fact["ref"] = fact["ref"].replace(fragment, "xxxx")
    return True


def fragment_safe(body: bytes, pending: Issued | None, fragment: Fragment) -> bool:
    """在独立解码副本中只扣除本次原位引用的短串，其他字段和非抽取请求照查。"""
    try:
        packet = decode(body)
        messages = packet["messages"]
        if (
            not isinstance(messages, list)
            or len(messages) != 2
            or [row["role"] for row in messages] != ["system", "user"]
        ):
            return False
        user = decode(messages[1]["content"].encode())
    except (BusinessError, KeyError, TypeError, AttributeError):
        return False
    if pending is not None and not _match(user, pending, fragment):
        return False
    messages[1]["content"] = user
    return fragment not in re.sub(r"[\W_]+", "", json.dumps(packet, ensure_ascii=False))
