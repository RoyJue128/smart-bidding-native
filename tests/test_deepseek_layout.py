"""合成签字栏、联系方式表格和 OCR 版式的回环检查。
仅保存检查布尔值，失败断言不打印身份值、请求体或生成正文。
"""

import json
import re
from dataclasses import dataclass, field
from typing import Never

import pytest

from apps.api.clients import deepseek_wire
from apps.api.clients.deepseek_extract import isolated, private_names
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import Point, QuestionContext
from apps.api.domain.tenders import Line
from tests.deepseek_refs_stub import Issued, fragment_safe, issued_refs
from tests.deepseek_stub import Ledger, deepseek_stub

_NAME = "拟例丙"
_NUMBER = "100" + "0472" + "0000"
_OFFICE = "000-76543210"
_SPEC = "投标人须提供耐候性试验报告，盐雾试验不得少于72小时。"
_MAIL = "xyzdemo@example.invalid"
_MARKERS = (_NAME, _NUMBER, _OFFICE, "76543210", "xyzdemo", "example", "invalid")
_Q = QuestionContext(1, ("state:in_progress", "clauses:1", "confirmed:0", "critical:0"), ("s1",))


@dataclass
class _Gate(Ledger):
    private_names: tuple[str, ...] = field(default=(), repr=False)
    points: tuple[Point, ...] = field(default=(), repr=False)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden() -> Never:
        pytest.fail("测试仅允许回环")

    monkeypatch.setattr(deepseek_wire, "official", forbidden)


def _rows(*values: str) -> tuple[Line, ...]:
    return tuple(
        Line(str(index), text, "技术条款", "1.1", 1, (0, 0, 1, 1), "1", "1", True)
        for index, text in enumerate(values, 1)
    )


def _private(body: bytes, refs: Issued | None = None) -> bool:
    text = json.dumps(json.loads(json.loads(body)["messages"][1]["content"]), ensure_ascii=False)
    compact = re.sub(r"[\W_]+", "", text).lower()
    full = any(re.sub(r"[\W_]+", "", value) in compact for value in _MARKERS)
    return not fragment_safe(body, refs, "0472") or full


def _verify(rows: tuple[Line, ...]) -> None:
    with deepseek_stub() as stub, issued_refs() as refs:
        safe = []

        def inspect(body: bytes) -> bool:
            data = json.loads(json.loads(body)["messages"][1]["content"])["data"]
            intact = any(_SPEC in fact["sentence"] for fact in data["facts"])
            safe.append((not _private(body, refs), intact))
            return True

        stub.inspect = inspect
        gate = _Gate(stub, private_names=private_names(rows))
        excluded = isolated(rows)
        stub.client.bind(gate).extract(tuple(row for row in rows if row.ref not in excluded))
        assert safe == [(True, True)]
        assert stub.authenticated == 1


@pytest.mark.parametrize(
    "label",
    (
        "法定代表人（签字或盖章）：",
        "委托代理人（签名）__",
        "授权代表签字：",
        "签字栏：",
        "签署人：",
        "签章人：",
        "投标人代表（签字）：",
        "经办人签字：",
    ),
)
def test_signature_does_not_erase_the_adjacent_specification(label: str) -> None:
    _verify(_rows(label + _NAME + "，" + _SPEC))


@pytest.mark.parametrize(
    "row",
    (
        f"| 联系人 | {_NAME} | 联系电话 | {_NUMBER} | ",
        f"联 系 人：拟 例 丙   手 机：{_NUMBER} ",
        f"采购联系人\t{_NAME}\t{_OFFICE}\t",
        f"姓名 / 电话：{_NAME} / {_NUMBER}，",
        f"技术联系人：{_NAME}（{_NUMBER}），",
        f"{_NAME}  {_NUMBER}，",
        f"负责人 {_NAME}，办公电话 {_OFFICE}；",
    ),
)
def test_table_contact_and_telephone_before_technical_context(row: str) -> None:
    _verify(_rows(row + _SPEC))


@pytest.mark.parametrize(
    "label", ("联系人：", "联 系 人", "项目负责人（签字）：", "法定代表人：", "授权代表签名")
)
def test_role_then_name_then_repeated_in_prose(label: str) -> None:
    rows = _rows(label, _NAME + "，" + _SPEC, "现场要求由拟 例 丙复查工装。")
    _verify(rows)
    assert _NAME in private_names(rows)


def test_column_headers_then_cells_and_later_contact_in_qa() -> None:
    rows = _rows("序号 | 联系人 | 电话 | 职责", "1 | 拟例丙 | " + _NUMBER + " | " + _SPEC)
    _verify(rows)
    with deepseek_stub() as stub:
        gate = _Gate(
            stub,
            private_names=private_names(rows),
            points=(Point("s1", "requirement", f"由{_NAME}核对试验技术条件。"),),
        )

        def inspect(body: bytes) -> bool:
            return (
                not _private(body)
                and "试验技术条件" in body.decode()
                and "如何复核" in body.decode()
            )

        stub.inspect = inspect
        stub.client.bind(gate).ask("拟 例 丙如何复核？", _Q)
        assert stub.authenticated == 1


@pytest.mark.parametrize(
    "contact",
    (
        "电子邮箱：x y z d e m o ＠ e x a m p l e ． i n v a l i d",
        "电子邮件：xyz demo @ example . invalid",
        "请寄至xyz.demo @ example . invalid",
        "联系电话：0 0 0 — 7 6 5 4 3 2 1 0",
        "手机号码：１ ０ ０　０ ４ ７ ２　０ ０ ０ ０",
        "电话：（000）7654-3210",
    ),
)
def test_ocr_separators_and_business_context(contact: str) -> None:
    _verify(_rows(contact + "，" + _SPEC))


def test_referenced_contact_not_accepted_in_model_text() -> None:
    rows = _rows(f"项目负责人（签字）：{_NAME}")
    with deepseek_stub() as stub:
        gate = _Gate(
            stub, private_names=private_names(rows), points=(Point("s1", "requirement", _SPEC),)
        )
        stub.content = json.dumps({"text": "交给拟例丙复核。"})
        with pytest.raises(BusinessError) as exc:
            stub.client.bind(gate).ask("如何复核？", _Q)
        assert exc.value.code == Code.BAD
        assert gate.finished == [(gate.started[0][0], "rejected")]


@pytest.mark.parametrize(
    "text",
    (
        "现场巡检",
        "抽检率",
        "复核人须执行验收规定",
        "联系人应在到货前核对清单",
        "签字栏应由授权代表填写",
    ),
)
def test_short_business_words_do_not_become_private_names(text: str) -> None:
    assert not private_names(_rows(text))
    assert not isolated(_rows(text))


@pytest.mark.parametrize(
    "row",
    (
        "联 系 人：拟 例 丙，",
        "技术负责人（签字） 拟　例　丙；",
        "经办人：拟 例 丙  联系电话：100 0472 0000，",
        "签字人 姓名：拟 例 丙，",
    ),
)
def test_spaced_name_also_protects_later_unspaced_mentions(row: str) -> None:
    rows = _rows(row + _SPEC, "样品须交拟例丙保管。")
    _verify(rows)
    assert _NAME in private_names(rows)


@pytest.mark.parametrize(
    "row", ("设备试验报告", "投标要求", "材料清单", "交付期限", "抽检项目", "含税报价")
)
def test_business_cells_near_phone_are_not_person_names(row: str) -> None:
    assert row not in private_names(_rows(f"{row}  {_NUMBER}"))


def test_ocr_mail_split_across_rows_is_local_only() -> None:
    rows = _rows("电子邮箱：xyz demo @", "example . invalid，" + _SPEC)
    _verify(rows)


def test_known_name_survives_neither_column_order_nor_spelling_change() -> None:
    rows = _rows(
        "序号 | 固话 | 联系人 | 业务规格",
        "1 | " + _OFFICE + " | 拟例丙 | " + _SPEC,
        "技术报告必须由拟-例-丙复核。",
    )
    _verify(rows)
    assert _NAME in private_names(rows)


@pytest.mark.parametrize("label", ("（签字）", "（项目联系人）", "（授权代表签名）"))
def test_name_before_signature_role_in_a_field(label: str) -> None:
    _verify(_rows(f"{_NAME}{label}，" + _SPEC, "现场验收要求由拟例丙参与。"))


@pytest.mark.parametrize(
    "row",
    (
        "授权委托人（签字或盖章）：拟例丙，",
        "联系人及手机号：拟例丙，100 0472 0000，",
        "投标经办人：拟例丙，",
        "签章：拟例丙，",
        "联 系 人 | 拟例丙 | 座机 | 7654-3210 | ",
    ),
)
def test_signature_and_contact_variants(row: str) -> None:
    _verify(_rows(row + _SPEC, "须将验收资料提交拟例丙。"))


def test_phone_and_name_in_contiguous_table_rows() -> None:
    rows = _rows("姓名 | 座机 | 材料要求", "拟例丙 | 76543210 | " + _SPEC, "须将报告送交拟例丙。")
    _verify(rows)
