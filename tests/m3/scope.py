"""记录选包后实际送入本机抽取器的章节与引用，验证没有跨包、跨章或虚构来源。
记录仅随测试进程存活，不代造候选或修改结果，不开启外发。
"""

from decimal import Decimal

from apps.api.clients.offline import OfflineExtractor
from apps.api.domain.tenders import Candidate, Line, Tenders
from tests.m1.scenarios import PROJECTS
from tests.m2.service import Group
from tests.m2.wire import Receipt, read
from tests.m3.materials import conflicts
from tests.m3.review import batch, blocked
from tests.m3.wire import SCAN, State, finish, select, upload


class Observe(OfflineExtractor):
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[Line, ...], tuple[Candidate, ...]]] = []

    def extract(self, lines: tuple[Line, ...]) -> tuple[Candidate, ...]:
        """记录实际调用，检查范围、返回引用和保守上限，不接受跨章、混包和虚构范本。"""
        result = super().extract(lines)
        refs = {row.ref for row in lines}
        assert len(refs) == len(lines) and len({row.chapter for row in lines}) == 1
        assert len({row.package for row in lines if row.package}) <= 1
        assert all(candidate.ref in refs and candidate.table != "templates" for candidate in result)
        assert all(c.confidence is None or Decimal(c.confidence) <= 80 for c in result)
        self.calls.append((lines, result))
        return result

    def verify(self, group: Group, state: State) -> None:
        """核对每个候选回到当前版本原片段，另一包不得进入抽取器。"""
        lines = [line for inputs, _ in self.calls for line in inputs]
        assert {row.package for row in lines} == {"", "2"}
        assert all("488" not in row.text and "700" not in row.text for row in lines)
        refs = {item.ref for _, results in self.calls for item in results}
        assert refs
        with group.db.begin(group.peer_uid) as tx:
            assert isinstance(tx, Tenders)
            snapshot = tx.tender(state.id)
            assert snapshot and snapshot.revision == state.revision
            by_ref = {row.ref: row for row in lines}
            published = {c.line.ref: c.line for c in snapshot.clauses}
            assert all(published[key] == by_ref[key] for key in refs)


def cross_chapter(group: Group, observer: Observe) -> None:
    """跨章数值冲突保留两条，规则红线仍优先，文档中的动作文本不得触发确认。"""
    client = group.first
    observer.calls.clear()
    issue = read(client.post(PROJECTS, json=upload(conflicts())), Receipt, 202)
    check = finish(client, issue, SCAN)
    assert not observer.calls
    ready = select(client, check, "all")
    assert len(observer.calls) >= 2 and all(not row.confirmed for row in ready.rows)
    lower, upper = ready.one("1个月"), ready.one("3个月")
    assert (lower.page, upper.page) == (1, 2) and lower.chapter != upper.chapter
    assert lower.anchorId != upper.anchorId and lower.confidence is upper.confidence is None
    assert lower.source == upper.source == "rule"
    red = ready.one("15%")
    assert red.risk == "red" and red.star and red.critical and red.source == "rule"
    state = batch(client, ready)
    for key in ("1个月", "3个月", "15%"):
        assert not state.one(key).confirmed
    blocked(client, state)
