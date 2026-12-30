# 仅对临时构造的非敏感输入检查文档边界。
# 两个候选的实际扫描对照走离线入口，不能用静态检查充当识别结果。
import json
from decimal import Decimal
from pathlib import Path

import pytest

from apps.api.clients.documents.fields import candidates
from apps.api.clients.documents.ocr import recognize
from apps.api.clients.documents.parse import LocalDocuments
from apps.api.domain.errors import BusinessError
from apps.api.domain.library import FieldValue, Parsed


def test_invalid_scan() -> None:
    with pytest.raises(BusinessError, match="INVALID_REQUEST"):
        recognize(b"not-a-scan")


class BoundaryDocuments(LocalDocuments):
    """只替换解析返回值，保留真实预览；两条置信度用于确定性接口回归。"""

    def parse(self, content: bytes, mime: str, category: str) -> Parsed:
        if not content or mime != "image/png" or category != "qualification":
            raise ValueError("仅支持合成资质扫描页")
        return Parsed(
            ("合成资质",),
            (
                FieldValue("code", "Q-01", "84.99", 1),
                FieldValue("issuer", "测试机构", "85.00", 1),
                FieldValue("expires", "2099-12-31", "99.00", 1),
            ),
        )


def test_decimal_threshold() -> None:
    rows = (
        ("证书编号：Q-01", Decimal("0.849999")),
        ("发证机关：测试机构", Decimal("0.85")),
        ("有效期至：2099年12月31日", Decimal("0.99")),
    )
    expected = BoundaryDocuments().parse(b"fixture", "image/png", "qualification")
    assert candidates("qualification", (rows,)) == expected.fields


def test_missing_contract_page() -> None:
    raw = Path("sample_data/bidder_profile_uav_grid_sample.json").read_bytes()
    rows = json.loads(raw)["contracts_performance"]
    item = next(row for row in rows if row["code"] == "PERF-006")
    evidence = (
        ("has_stamped_pages", "双方盖章"),
        ("has_date_page", "签订日期：2020-01-01"),
        ("has_scope_page", "合同供货范围"),
    )
    pages = tuple(((label, Decimal(1)),) for key, label in evidence if item[key])
    missing = (("缺少供货范围页", Decimal(1)),)
    assert [(f.name, f.page) for f in candidates("contract", (*pages, missing))] == [
        ("stamp", 1),
        ("date", 2),
    ]


@pytest.mark.parametrize(
    ("mime", "category"),
    [
        ("image/png", "history"),
        ("text/plain", "template"),
        ("application/pdf", "company"),
        ("image/png", "bad"),
    ],
)
def test_unsupported_file(mime: str, category: str) -> None:
    with pytest.raises(BusinessError, match="INVALID_REQUEST"):
        LocalDocuments().parse(b"invalid", mime, category)


@pytest.mark.parametrize(
    ("page", "alias"), [(0, "test"), (True, "test"), (1, ""), (3, "  "), (2, "a/b")]
)
def test_preview_requires_page_and_mark(page: int, alias: str) -> None:
    with pytest.raises(BusinessError):
        LocalDocuments().preview(b"invalid", "image/png", page, alias)


def test_product_candidates() -> None:
    lines = (("供应商：材料厂", Decimal(1)), ("型号：P", Decimal(1)), ("参数：测试", Decimal(1)))
    assert [f.name for f in candidates("product", (lines,))] == ["supplier", "model", "parameters"]
    assert candidates("history", (lines,)) == ()
