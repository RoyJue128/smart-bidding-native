"""独立检查双包 PDF 的法定目录和报价变动，防止误用同一份业务计算。
不运行文档容器、服务、浏览器或联网模型。
"""

from decimal import Decimal

from tests.m3.materials import OPEN
from tests.m4.materials import Line, quote_rows
from tests.m5.materials import CHANGED, OTHER, TITLES, altered, source


def test_book_has_two_package_boundaries_and_one_control() -> None:
    with OPEN(stream=source().body, filetype="pdf") as pdf:
        assert len(pdf) == 6
        text = (pdf[2].get_text() + pdf[3].get_text()).replace(" ", "")
        assert all(title in text for title in TITLES)
        assert "两个月" in text and "三个月" in text and "【单位】" in text
        assert OTHER not in text and OTHER in pdf[5].get_text().replace(" ", "")
        assert "165万元" in pdf[4].get_text().replace(" ", "")


def _sum(lines: tuple[Line, ...]) -> Decimal:
    return sum(
        (Decimal(qty) * Decimal(unit) for _, qty, unit, role in lines if role != "part"),
        start=Decimal(0),
    )


def test_amount_moves_in_yuan_without_adding_spare_parts() -> None:
    before = _sum(quote_rows())
    after = _sum(altered())
    assert before == Decimal("462.00") and after == Decimal(CHANGED)
    assert (after - before) * 10_000 == 500
