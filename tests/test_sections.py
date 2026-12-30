# 以确定性输入验证人工正文与建议隔离、并发保护和回退。
# 不依赖时钟或外部技能。
import pytest

from apps.api.domain import versions
from apps.api.domain.authoring import Brief, Section, Snapshot
from apps.api.domain.clauses import build
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Line, Tender
from apps.api.domain.versions import digest, edit, restore
from apps.api.domain.workflow import Stage, advance, authorize
from apps.api.domain.writing import inspect_draft, suggestion


def test_concurrent_save_and_restore() -> None:
    original = Section("s", 1, " 原文\n", "第一段\n第二段", True)
    saved = edit(original, 1, "append", None, 2, False)
    assert saved.version == 2 and saved.human == " 原文\n\n第二段" and not saved.confirmed
    with pytest.raises(BusinessError) as exc:
        edit(saved, 1, "save", "并发旧稿", None, True)
    assert exc.value.code == Code.STALE
    source = Snapshot(1, original.human, digest(original.human))
    copy = restore(saved, 2, source)
    assert copy.version == 3 and copy.human == original.human and copy.draft == original.draft
    assert source.version == 1 and saved.human != copy.human
    with pytest.raises(BusinessError):
        restore(saved, 2, Snapshot(1, "串改", source.digest))


def test_overwrite_requires_confirmation() -> None:
    state = Section("x", 1, "人工正文", "草稿")
    with pytest.raises(BusinessError):
        edit(state, 1, "replace", None, 1, False)
    assert edit(state, 1, "replace", None, 1, True).human == "草稿"


@pytest.mark.parametrize("fifth", [Stage.OPEN, Stage.ACTIVE])
def test_restoration_marks_all_downstream_without_unlocking(fifth: Stage) -> None:
    before = (Stage.CONFIRMED,) * 4 + (fifth, Stage.LOCKED)
    states = versions.after_restore(before)
    assert states == (Stage.CONFIRMED,) * 3 + (Stage.ACTIVE, Stage.REVIEW, Stage.REVIEW)
    for number in (5, 6):
        with pytest.raises(BusinessError) as exc:
            authorize(states, number)
        assert exc.value.code == Code.STAGE
    confirmed = advance(states, 4, human=True, ready=True)
    authorize(confirmed, 5)
    with pytest.raises(BusinessError) as exc:
        authorize(confirmed, 6)
    assert exc.value.code == Code.STAGE


def test_history_cannot_supply_facts_or_resolve_conflicting_terms() -> None:
    lines = (
        Line("1", "试运行三个月", "技术要求", "1", 1, None),
        Line("2", "试运行六个月", "服务要求", "2", 2, None),
    )
    tender = Tender(1, 1, "ready", (), clauses=build(1, lines, {}, ("*",)))
    brief = Brief("technical", history=("h1",))
    value, issues = inspect_draft("技术说明", brief, tender)
    assert tuple(i.kind for i in issues) == ("missing", "conflict")
    assert "【待补充：本章有效材料】" in value and "人工核对" in value
    before = Section("s", 2, "现有正文", confirmed=True)
    after = suggestion(before, value, (), issues, ("请补齐材料", "请复核期限"))
    assert (after.human, after.version, after.confirmed) == ("现有正文", 2, True)
    with pytest.raises(BusinessError):
        suggestion(before, value, (), issues, ("遗漏第二项",))
    for invalid in ("试运行六个月", "我方保证达标", "报价为80万元"):
        with pytest.raises(BusinessError):
            inspect_draft(invalid, brief, tender)
