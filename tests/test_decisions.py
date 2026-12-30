# 人工动作不能改写规则结果，确认的依据必须仍有效。
# 使用合成条款及状态测试放行边界。
from dataclasses import replace
from unittest.mock import Mock
from uuid import UUID

import pytest

from apps.api.domain.decisions import allowed, validate
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Library, Rules
from apps.api.domain.matches import Decision, Evidence, Finding, Matches
from apps.api.domain.operations import FileObjects
from apps.api.domain.records import Project
from apps.api.domain.tenders import Clause, Document, Line, Package, Tender
from apps.api.domain.workflow import Actor, Stage
from apps.api.services.match_state import load
from apps.api.services.match_tasks import _advise
from apps.api.services.matching import refresh

RED = Finding("a", "d1-1", "redlines", "STAR_1", "red", "缺截图", ("screenshot",))


def test_note_does_not_release_red() -> None:
    note = Decision("a", "manual_note", "人工核对仍需补齐资料")
    validate(RED, note)
    assert not allowed((RED,), (note,))
    assert not allowed((RED,), ())
    deferred = replace(note, action="deferred", reason="等待补件后复核原文")
    validate(RED, deferred)
    assert allowed((RED,), (deferred,))
    assert not allowed((replace(RED, rule="LIMIT"),), (deferred,))
    with pytest.raises(BusinessError):
        validate(RED, replace(deferred, reason="一二三 四五六七  "))


def test_history_and_incomplete_supplement_are_not_clearance() -> None:
    source = Evidence("history", 1, 2, 3)
    history = Decision("a", "referenced_history", "", source=source)
    validate(RED, history)
    assert not allowed((RED,), (history,))
    with pytest.raises(BusinessError):
        validate(RED, replace(history, source=replace(source, kind="asset")))
    supplement = Decision("a", "added_asset", "", source=replace(source, kind="asset"))
    validate(RED, supplement)
    assert not allowed((RED,), (supplement,))
    assert allowed((replace(RED, risk="green"),), (supplement,))


def test_advice_only_for_red_or_amber() -> None:
    calls: list[tuple[str, str, str, tuple[str, ...]]] = []

    class Adapter:
        def advise(self, skill: str, rule: str, risk: str, missing: tuple[str, ...]) -> str:
            calls.append((skill, rule, risk, missing))
            return "复核原件"

    adapter = Adapter()
    assert not _advise(replace(RED, risk="green", missing=()), adapter)
    assert not calls
    assert _advise(RED, adapter) == "复核原件"
    _advise(replace(RED, rule="POWER", risk="amber", missing=("powerW",)), adapter)
    assert calls == [
        ("gap-remediation-advisor", "STAR_1", "red", ("screenshot",)),
        ("deviation-table-draft", "POWER", "amber", ("powerW",)),
    ]


class _Unit(Matches, Library, FileObjects):
    """隔离接口形状。模拟查询限定在本次合成项目。"""


def _active() -> Mock:
    unit = Mock(spec=_Unit)
    unit.actor = Actor(UUID(int=1), 1, "测试")
    unit.file_object.return_value = (1, "orgs/1/" + "a" * 32, 1)
    stages = (Stage.CONFIRMED, Stage.OPEN, *(Stage.LOCKED for _ in range(4)))
    project = Project(5, "测试", 2, "drafting", 2, None, stages)
    unit.project.return_value = project
    line = Line(
        "1",
        "最高投标限价100万元",
        "第一章",
        "1.1",
        1,
        (0.1, 0.1, 0.9, 0.2),
        package="1",
        confidence="1",
    )
    clause = Clause(
        "d1-1", 1, line, "metadata", "", "100", "red", True, False, "rule", line.text, True
    )
    document = Document(1, 1, 1, "primary_tender", "application/pdf", "a" * 64, 1)
    unit.tender.return_value = Tender(
        5,
        2,
        "ready",
        (document,),
        packages=(Package("1", "第一包"),),
        package="1",
        clauses=(clause,),
    )
    unit.rules.return_value = Rules(revision=1, limit_warn_pct="90")
    unit.matching.return_value = None
    unit.matchable_projects.return_value = [5]
    unit.save_matching.side_effect = lambda state, states: state
    return unit


def test_recompute_includes_unmatched_projects_and_guards_versions() -> None:
    tx = _active()
    request = UUID(int=2)
    refresh(tx, request, 1)
    tx.matchable_projects.assert_called_once_with()
    tx.projects.assert_not_called()
    tx.save_matching.assert_called_once()
    saved, states = tx.save_matching.call_args.args
    assert (saved.project, saved.revision, saved.rule_version) == (5, 3, 1)
    assert states[1] == Stage.OPEN and saved.findings[0].risk == "amber"
    tx.log.assert_called_once_with(request, "校验规则重算", "项目/5", "成功")
    with pytest.raises(BusinessError) as conflict:
        refresh(tx, request, 0)
    assert conflict.value.code == Code.STALE
    tx.save_matching.assert_called_once()


def test_rules_reopen_only_when_eligible() -> None:
    tx = _active()
    tx.matchable_projects.return_value = []
    refresh(tx, UUID(int=3), 1)
    tx.save_matching.assert_not_called()
    tx.project.assert_not_called()
    tx.matchable_projects.return_value = [5]
    tx.project.return_value = replace(tx.project.return_value, status="archived")
    with pytest.raises(BusinessError) as denied:
        refresh(tx, UUID(int=4), 1)
    assert denied.value.code == Code.DENIED
    tx.save_matching.assert_not_called()


@pytest.mark.parametrize(("org", "revision", "code"), [(2, 1, Code.DENIED), (1, 2, Code.STALE)])
def test_original_required(org: int, revision: int, code: Code) -> None:
    tx = _active()
    tx.file_object.return_value = (org, f"orgs/{org}/" + "a" * 32, revision)
    with pytest.raises(BusinessError) as failure:
        load(tx, 5, 2, 1)
    assert failure.value.code == code
    tx.matching.assert_not_called()
