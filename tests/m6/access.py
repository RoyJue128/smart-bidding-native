"""按项目和阶段验证三入口、证明有效期及显式导出确认。
只由已登录的临时成员发起正常业务请求，不绕过私桶授权。
"""

from unittest.mock import patch

from apps.api.clients.storage import SupabaseStorage
from tests.m2.service import Group
from tests.m2.wire import Change, denied, read, request
from tests.m3.projects import locked
from tests.m3.wire import Advance, route, tables
from tests.m5.observations import recorded
from tests.m6.jobs import stored
from tests.m6.records import bindings
from tests.m6.wire import (
    CONFIRM,
    CONFLICT,
    EXPORT,
    IGNORE,
    LAYOUTS,
    PAGES,
    STALE,
    Config,
    Ignored,
    View,
    draft,
    view,
)

DEFAULT = Config(marginTop="2.54", fontLabel="宋体", lineHeight="1.5", showSealBox=True)
ALT = Config(marginTop="3.00", fontLabel="黑体", lineHeight="1.75", showSealBox=True)


def unavailable(group: Group, item: Change) -> None:
    """正文未确认时，即使阶段五已被标为待核，也不得查询或创建排版。"""
    query = {"revision": item.revision}
    current = tables(group.peer, item)
    for stage in (5, 6):
        locked(group.peer, current, stage)
    path = route(item, LAYOUTS)
    form = request(item.revision, config=DEFAULT.model_dump(), source="manual")
    denied(group.first.get(path, params=query), 409, "STAGE_CONFLICT")
    denied(group.first.post(path, json=form), 409, "STAGE_CONFLICT")


def empty(group: Group, item: Change) -> View:
    """核实阶段五首次进入及本机建议的影响范围，未触碰内容或证明。"""
    current = view(group.first, item)
    assert current.status == "empty" and current.states[4:] == ["not_started", "locked"]
    assert current.suggestion and current.suggestion.config == DEFAULT
    assert current.config != DEFAULT and current.config.fontLabel == DEFAULT.fontLabel
    form = request(item.revision)
    result = read(group.first.post(route(item, IGNORE), json=form), Ignored)
    assert (result.id, result.revision) == (item.id, item.revision)
    recorded(group, form)
    assert view(group.peer, item) == current
    path = route(item, LAYOUTS)
    denied(group.other.get(path, params={"revision": item.revision}), 403, "FORBIDDEN")
    body = request(item.revision, config=current.config.model_dump(), source="manual")
    denied(group.other.post(path, json=body), 403, "FORBIDDEN")
    for name, invalid in (("marginTop", "0.99"), ("marginTop", "5.01"), ("lineHeight", "1.50")):
        bad = {**current.config.model_dump(), name: invalid}
        form = request(item.revision, config=bad, source="manual")
        denied(group.first.post(path, json=form), 422, "INVALID_REQUEST")
    assert view(group.peer, item) == current
    return current


def blocked(group: Group, item: View) -> None:
    """任务完成不代表排版合格，失败证明不得放行确认或草稿下载。"""
    assert item.status == "blocked" and item.proof and not item.proof.passed
    assert item.proof.failures and item.states[4] != "confirmed"
    confirm = request(item.revision, confirmed=True)
    denied(group.first.post(route(item, CONFIRM), json=confirm), 409, CONFLICT)
    denied(group.first.post(route(item, EXPORT), json=draft(item)), 409, CONFLICT)
    assert view(group.peer, item) == item
    locked(group.first, tables(group.peer, item), 6)


def obsolete(group: Group, prior: View, current: View) -> None:
    """旧版本、旧页与移到新版的旧证明均不得作为当前结果。"""
    assert prior.id == current.id and prior.revision < current.revision
    query = {"revision": prior.revision}
    client = group.first
    denied(client.get(route(prior, LAYOUTS), params=query), 409, STALE)
    denied(client.get(route(prior, PAGES), params={**query, "page": 1}), 409, STALE)
    denied(client.post(route(prior, EXPORT), json=draft(prior)), 409, STALE)
    form = {**draft(prior), "revision": current.revision}
    reply = client.post(route(current, EXPORT), json=form)
    assert reply.status_code == 409 and reply.json()["code"] in {STALE, CONFLICT}
    assert view(group.peer, current) == current


def advance(group: Group, item: View) -> View:
    """确认只推进一个版本，当前有效的文件、页面及证明应原样保留。"""
    assert item.status == "ready" and item.proof and item.proof.passed
    before = stored(group, item)
    original = bindings(group, before)
    locked(group.first, tables(group.first, item), 6)
    body = request(item.revision, confirmed=True)
    path = route(item, CONFIRM)
    denied(group.other.post(path, json=body), 403, "FORBIDDEN")
    receipt = read(group.first.post(path, json=body), Advance)
    assert (receipt.id, receipt.revision, receipt.stage) == (item.id, item.revision + 1, 6)
    # 以同一请求号重放，确认回执须在读取任一产物前返回。
    storage: SupabaseStorage = group.app.state.storage
    with patch.object(storage, "read", wraps=storage.read) as observed:
        assert read(group.first.post(path, json=body), Advance) == receipt
        observed.assert_not_called()
    recorded(group, body)
    result = view(group.peer, receipt)
    assert result.status == result.states[4] == "confirmed"
    assert result.proof == item.proof and result.pages == item.pages
    after = stored(group, result)
    assert bindings(group, after) == original and len(original) == 2
    assert (after.docx, after.pdf, after.job) == (before.docx, before.pdf, before.job)
    endpoint = route(item, "stages/6")
    assert group.peer.get(endpoint).status_code == 200
    assert group.peer.get(endpoint.removeprefix("/api")).status_code == 200
    return result
