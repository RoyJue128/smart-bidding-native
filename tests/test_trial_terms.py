# 用跨章的试运行条款验证冲突提醒和同值比较。
# 不读原 PDF，也不把期限写入人工正文。
import pytest

from apps.api.domain.authoring import Brief
from apps.api.domain.clauses import build
from apps.api.domain.errors import BusinessError
from apps.api.domain.tenders import Line, Tender
from apps.api.domain.writing import inspect_draft


@pytest.mark.parametrize(
    ("first", "second", "conflict"),
    [("两", "三", True), ("二", "两", False), ("两", "2", False), ("二", "2", False)],
)
def test_trial_months(first: str, second: str, conflict: bool) -> None:
    lines = (
        Line("7", f"4.2 试运行期限为{first}个月", "第四章 合同条款", "4.2", 4, None),
        Line("9", f"5.7 试运行期限为{second}个月", "第五章 供货要求", "5.7", 5, None),
    )
    tender = Tender(1, 2, "ready", (), clauses=build(1, lines, {}, ("*",)))
    for _ in range(2):
        draft, issues = inspect_draft("服务方案", Brief("service"), tender)
        assert sum(i.kind == "conflict" for i in issues) == int(conflict)
        assert ("请人工核对" in draft) == conflict
        assert "个月" not in draft
    assert tuple((c.id, c.text, c.line) for c in tender.clauses) == (
        ("d1-7", lines[0].text, lines[0]),
        ("d1-9", lines[1].text, lines[1]),
    )


def test_suggestion_cannot_make_a_trial_commitment() -> None:
    with pytest.raises(BusinessError):
        inspect_draft("试运行期限为两个月", Brief("service"), Tender(1, 2, "ready", ()))
