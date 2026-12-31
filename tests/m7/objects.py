"""限隔离演练库。观测正式上传的键，仅输出数量，验证失败撤下与成功绑定互不影响。"""

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import patch

import pytest

from apps.api.clients.storage import BUCKET, SupabaseStorage
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.workflow import Actor
from tests.m2.service import Group
from tests.m6.jobs import payload, stored
from tests.m7.decisions import report
from tests.m7.probe import Probe
from tests.m7.wire import Page


@contextmanager
def candidates(group: Group) -> Iterator[list[str]]:
    """只收集本次实际写入成功的候选，不替代私桶响应。"""
    storage: SupabaseStorage = group.app.state.storage
    original = storage.put
    keys: list[str] = []

    def put(actor: Actor, key: str, content: bytes, mime: str) -> None:
        original(actor, key, content, mime)
        keys.append(key)

    with patch.object(storage, "put", put):
        yield keys


def _count(probe: Probe, keys: list[str]) -> int:
    with probe.stack.admin() as db:
        db.execute("set transaction read only")
        [(count,)] = db.execute(
            "select count(*) from storage.objects where bucket_id=%s and name=any(%s)",
            (BUCKET, keys),
        ).fetchall()
        assert type(count) is int
        return count


def removed(group: Group, probe: Probe, ready: Page, keys: list[str]) -> None:
    """过期后一个未绑定候选已实际移除，重新读取被拒。原排版对象仍可读。"""
    assert len(keys) == 1 and _count(probe, keys) == 0
    with group.db.begin(group.account.uid) as tx:
        actor = tx.actor
    with pytest.raises(BusinessError) as error:
        group.app.state.storage.read(actor, actor.org, keys[0])
    assert error.value.code == Code.DENIED
    layout = stored(group, ready)
    assert layout.docx and layout.pdf
    for artifact in (layout.docx, layout.pdf):
        payload(group, artifact)


def retained(group: Group, probe: Probe, page: Page, keys: list[str]) -> None:
    """候选和绑定一一对应。取回实物并核实长度和摘要。"""
    files = report(group, page).files
    assert len(files) == len(keys) == _count(probe, keys)
    assert set(keys) == {item.artifact.key for item in files}
    for item in files:
        payload(group, item.artifact)
