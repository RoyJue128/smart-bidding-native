# 用同一份报价验证四表和人民币大写联动。
# 不从网页或技能读取数值。
from dataclasses import replace

from apps.api.domain.authoring import Node
from apps.api.domain.clauses import build
from apps.api.domain.matches import Matching, Offer, Price
from apps.api.domain.tables import render_table, rendered
from apps.api.domain.tenders import Line, Tender


def test_tables_follow_quote() -> None:
    matched = Matching(1, 2, 0, "2", "confirmed", "a" * 64, Offer((Price("设备", "5", "46"),)))
    later = replace(matched, offer=Offer((Price("设备", "6", "46"),)))
    for mode in ("opening", "details", "business", "technical"):
        old = render_table(mode, matched)
        new = render_table(mode, later)
        assert "230.00" in old and "人民币贰佰叁拾万元整" in old
        assert "276.00" in new and "人民币贰佰柒拾陆万元整" in new
        assert "230.00" not in new


def test_template_uses_only_authorized_values() -> None:
    line = Line(
        "1",
        "一、投标函",
        "第六章",
        "",
        1,
        None,
        template="投标函",
        fields=("项目名称", "总报价", "签章"),
    )
    tender = Tender(1, 2, "ready", (), package="2", clauses=build(1, (line,), {}, ("*",)))
    node = Node(
        "r-d1-1", "", "投标函", anchor=tender.clauses[0].id, mode="template", mandatory=True
    )
    matched = Matching(1, 2, 0, "2", "confirmed", "a" * 64, Offer((Price("设备", "5", "46"),)))
    text = rendered(node, tender, matched, "合成项目")
    assert "项目名称：合成项目" in text and "总报价：230.00万元" in text
    assert "签章：【待补充：签章】" in text
