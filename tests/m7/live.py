"""在临时栈执行完整终审、正式双格式、单选与两种归档流程。
每条路径使用合成材料。只输出固定检查点、耗时和脱敏源码位置。
"""

import os
import sys
from collections.abc import Callable
from contextlib import redirect_stdout
from typing import TextIO

from apps.api.repositories.database import Unit
from scripts.dev.local_stack import Stack, isolated
from tests.m2.materials import LEGACY
from tests.m2.service import Group, _exercise
from tests.m2.wire import LOGS, Change, request
from tests.m3.wire import route
from tests.m4.evidence import Advice
from tests.m4.live import _f7
from tests.m4.runtime import location
from tests.m5.observations import offline, recorded
from tests.m5.prepare import prepare
from tests.m7.archives import abandon, copied, empty_project, submit, withdraw
from tests.m7.controls import complete
from tests.m7.decisions import clear, rescan, scan, start
from tests.m7.performance import interactions, parse, timed
from tests.m7.prepare import OTHER_BUYER, PURCHASER, SECONDARY, case, project, revise
from tests.m7.probe import Probe
from tests.m7.publish import download, single
from tests.m7.races import reclaim, rollback
from tests.m7.runtime import Adapters, exercise, serve
from tests.m7.wire import Page, view
from tests.test_audit import MODE
from tests.test_export_rls import run_export_rls

MISMATCH = "投标总价：463万元\n人民币壹元整\n落款日期：2030-02-31\n【待补充：验收证明】"
THIRD = "联调单选与历史对照"


def _mode(group: Group, value: bool) -> None:
    client = group.first
    before = client.get(MODE).json()
    assert before["connected"] is False
    form = request(before["revision"], offline=value)
    for _ in range(2):
        result = client.put(MODE, json=form)
        assert result.status_code == 200 and result.json() == {"revision": before["revision"] + 1}
    current = group.peer.get(MODE).json()
    assert current["offline"] is value and not current["connected"]
    recorded(group, form, "切换离线模式")


def _ledger(group: Group) -> None:
    offline(group)
    logs = group.first.get(LOGS, params={"kind": "audit", "days": 30})
    assert logs.status_code == 200 and "发布正式定稿" in logs.text and "此风险" not in logs.text
    external = group.first.get(LOGS, params={"kind": "outbound", "days": 30})
    assert external.status_code == 200 and external.json() == []


def _conflicts(page: Page, key: str) -> None:
    reds = {i.rule for i in page.issues if i.section == key and i.risk == "red"}
    assert {"AMOUNT", "UPPER", "SIGN_DATE", "LEGACY"} <= reds
    assert any(i.rule == "LEGACY_UNVERIFIED" and i.risk == "amber" for i in page.issues)
    assert any(i.kind == "placeholders" and i.risk == "amber" for i in page.issues)
    assert any(i.kind == "deferred" and i.state == "open" for i in page.issues)


def _dual(group: Group, probe: Probe, out: TextIO) -> None:
    _mode(group, True)
    inputs = prepare(group)
    first = case(group, probe, inputs)
    original = scan(group, start(group, first.current))
    assert original.states[5] == "in_progress" and original.summary.legacy > 0
    p95 = tuple(interactions(group, original, n) for n in (1, 2))
    print(
        "M7 毫秒 单双会话P95",
        p95,
        "匹配、扫描、验字",
        timed(group, first, original),
        file=out,
        flush=True,
    )
    approved = clear(group, rescan(group, original), optional=True)
    assert approved.summary.legacy == original.summary.legacy and approved.canExport
    print("M7 已核验 五检、遗留、重扫、拒绝后同号重试、重复请求与审计", file=out, flush=True)
    assert inputs.history.title == LEGACY[1]
    updated = revise(group, first, approved, LEGACY[1] + "\n" + MISMATCH)
    current = scan(group, start(group, updated.current))
    assert current.review != original.review and current.revision > original.revision
    _conflicts(current, updated.section)
    assert probe.briefs and probe.calls and not probe.invalid
    ready = clear(group, current, optional=True)
    assert ready.summary.legacy == current.summary.legacy
    print("M7 已核验 改稿失效、重排、历史标题、金额大小写、日期和占位符", file=out, flush=True)
    published = reclaim(group, probe, updated, ready)
    print("M7 已核验 旧领取拒绝、双格式实物、无水印、豁免首页与单次发布", file=out, flush=True)
    receipt = submit(group, published)
    item = copied(group, receipt)
    withdraw(group, item, receipt)
    _mode(group, False)
    _ledger(group)
    print("M7 已核验 并发归档、日期留空、副本撤下、定稿下载、零外发", file=out, flush=True)


def _entities(group: Group, identifier: int) -> set[str]:
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        return set(tx.legacy_entities(identifier))


def _single(group: Group, probe: Probe, out: TextIO) -> None:
    inputs = prepare(group)
    clean = case(group, probe, complete(group, inputs))
    page = scan(group, start(group, clean.current))
    assert page.summary.legacy == 0 and page.canExport
    assert all(i.risk == "green" for i in page.issues if i.kind in {"deferred", "placeholders"})
    word = rollback(group, probe, clean, page)
    assert not probe.pairs[-1].notices
    receipt = submit(group, word)
    item = copied(group, receipt)
    assert item.sanitized and item.status == "ready"
    print(
        "M7 已核验 两组全绿、发布事务过期回滚、单选 Word 无风险页、入库检索", file=out, flush=True
    )
    same = project(group, inputs, "同名招标人对照")
    assert PURCHASER not in _entities(group, same.matched.id)
    other = project(group, inputs, THIRD, OTHER_BUYER)
    assert {SECONDARY, PURCHASER} <= _entities(group, other.matched.id)
    sample = case(group, probe, other)
    prior = scan(group, start(group, sample.current))
    revised = revise(group, sample, prior, SECONDARY + "\n" + PURCHASER)
    hit = scan(group, start(group, revised.current))
    assert len([i for i in hit.issues if i.rule == "LEGACY" and i.risk == "red"]) == 2
    withdraw(group, item, receipt)
    assert not {SECONDARY, PURCHASER}.intersection(_entities(group, other.matched.id))
    current = scan(group, hit)
    assert not any(i.rule == "LEGACY" and i.risk == "red" for i in current.issues)
    pdf = single(group, probe, revised, clear(group, current), ("pdf",))
    copied(group, submit(group, pdf))
    _ledger(group)
    print("M7 已核验 旧实体、同名和撤下排除、单选 PDF、归档回读", file=out, flush=True)


def _general(group: Group, probe: Probe, out: TextIO) -> None:
    abandon(group, empty_project(group))
    print("M7 已核验 中止不产生历史和任务", file=out, flush=True)
    print("M7 毫秒 144页文本解析与首个进度", parse(group), file=out, flush=True)
    offline(group)


def _frozen(group: Group, item: Change, original: Page, state: str) -> Page:
    published = view(group.first, item)
    assert published.status == "published" and published.inputRevision == original.revision
    assert published.revision == original.revision + (2 if state == "archived" else 1)
    assert published.states == ["confirmed"] * 6
    with group.db.begin(group.peer_uid) as tx:
        assert isinstance(tx, Unit)
        assert tx.project(item.id).status == state
        tender = tx.tender(item.id)
        assert tender and tender.revision == original.revision
    response = group.first.get(route(item, "tables"), params={"revision": item.revision})
    print(
        "M7 成品",
        state,
        published.revision,
        published.inputRevision,
        "六阶段已确认",
        "reviews 200",
        "tables",
        response.status_code,
        flush=True,
    )
    assert response.status_code == (403 if state == "archived" else 409)
    return published


def rehearsal(group: Group, probe: Probe) -> None:
    """在演练库的独立组织使用完整适配器验证六阶段确认和已投归档。"""
    _mode(group, True)
    sample = case(group, probe, prepare(group))
    page = scan(group, start(group, sample.current))
    result = single(group, probe, sample, clear(group, page), ("docx", "pdf"))
    assert _frozen(group, result, page, "review") == result
    receipt = submit(group, result)
    item = copied(group, receipt)
    archived = _frozen(group, receipt, page, "archived")
    assert archived.snapshot == result.snapshot and archived.files == result.files
    download(group, archived, probe.pairs[-1])
    assert item.sanitized and item.status == "ready"
    _ledger(group)


def _prior(stack: Stack, out: TextIO) -> None:
    observer = Advice()
    serve(
        stack,
        Adapters(advisor=observer),
        lambda app, url: _exercise(stack, app, url, lambda group: _f7(group, observer, out)),
    )


def _run(stack: Stack, out: TextIO) -> int:
    stack.migrate()
    cases: dict[str, Callable[[], None]] = {
        "rls": lambda: run_export_rls(stack),
        "dual": lambda: exercise(stack, lambda g, p: _dual(g, p, out)),
        "single": lambda: exercise(stack, lambda g, p: _single(g, p, out)),
        "control": lambda: exercise(stack, lambda g, p: _general(g, p, out)),
        "f7": lambda: _prior(stack, out),
    }
    failures = 0
    for name, run in cases.items():
        try:
            run()
            print("M7 通过", name, file=out, flush=True)
        except Exception as error:
            failures += 1
            print("M7 未通过", name, location(error), file=out, flush=True)
    return int(bool(failures))


def main() -> int:
    """必须显式进入临时栈。任何断言、迁移或回收失败都返回非零。"""
    if not __debug__ or os.getenv("M7_LOCAL") != "1":
        return 2
    out = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                return _run(stack, out)
        except Exception as error:
            print("M7 未通过", location(error), file=out, flush=True)
            return 1


if __name__ == "__main__":
    sys.exit(main())
