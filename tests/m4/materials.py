"""从脱敏资料提取阶段二必要的定点数、证据编号和日期。
不读取生产数据，不使用样本内的资格判断或模型输出来生成断言。
"""

import json
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from tests.m2.materials import PROFILE, Upload, pdf
from tests.m3.materials import _term

OFFERS = ("407", "314", "471", "451", "464", "409", "475", "476", "480", "482", "487")
BENCHMARKS = (
    (5, 0, "421.400000"),
    (6, 1, "432.750000"),
    (10, 1, "454.125000"),
    (11, 2, "460.857143"),
)
HEADERS = ("itemName", "qty", "unitPriceWan", "role")
type Line = tuple[str, str, str, str]


class _Source(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)


class Contract(_Source):
    code: str = Field(pattern=r"^PERF-00[1-6]$")
    signed_date: date
    voltage_kv: int
    has_stamped_pages: bool
    has_date_page: bool
    has_scope_page: bool


class _Bidder(_Source):
    bid_deadline: date


class _Certificate(_Source):
    code: str
    expire_date: date | None


class _Database(_Source):
    in_itsec_or_nsstec_catalog: bool
    screenshot_attached: bool


class _Server(_Source):
    database_software: _Database


class _Legacy(_Source):
    compat_test_proof_attached: bool
    prescribed_commitment_letter_attached: bool


class _Stars(_Source):
    star_1_xinchuang: _Server
    star_3_legacy_monitor_compat: _Legacy


class _Technical(_Source):
    dock_max_input_power_w: int
    uav_max_wind_resistance_ms: int
    dock_shell_material: str


class _Row(_Source):
    item: str = Field(min_length=1, max_length=120)
    qty: int = Field(gt=0)
    unit_price_wan: Decimal
    subtotal_wan: Decimal


class _Parts(_Source):
    single_fixed_dock_unit_price_wan: Decimal
    single_fixed_dock_disassembled_parts_sum_wan: Decimal


class _Pricing(_Source):
    line_items_summary: list[_Row] = Field(min_length=7, max_length=7)
    parts_to_whole_ratio_sample: _Parts
    max_bid_limit_wan: Decimal
    total_bid_price_wan: Decimal


class Sample(_Source):
    bidder: _Bidder
    qualifications_and_certs: list[_Certificate]
    contracts_performance: list[Contract]
    mandatory_star_clause_readiness: _Stars
    proposed_technical_specs: _Technical


def profile() -> Sample:
    """读取样本的非财务字段，缺必要预标时只给出固定错误。"""
    try:
        return Sample.model_validate_json(PROFILE.read_bytes(), strict=True)
    except (OSError, ValidationError):
        raise ValueError("请核对阶段二配套脱敏样本") from None


def quote_rows() -> tuple[Line, ...]:
    """返回七个报价项和独立拆件总价。拒绝与脱敏样本不符的整机单价或小计。"""
    try:
        raw = json.loads(PROFILE.read_bytes(), parse_float=Decimal)
        quote = _Pricing.model_validate(raw["proposed_commercial_pricing"], strict=True)
    except (OSError, ValueError, TypeError, KeyError):
        raise ValueError("请核对脱敏样本报价字段及精度") from None
    assert quote.total_bid_price_wan == 462 and quote.max_bid_limit_wan == 488
    parts = quote.parts_to_whole_ratio_sample
    assert parts.single_fixed_dock_unit_price_wan == quote.line_items_summary[0].unit_price_wan
    result: list[Line] = []
    for index, entry in enumerate(quote.line_items_summary):
        assert entry.qty * entry.unit_price_wan == entry.subtotal_wan
        role = "item" if index else "whole"
        result.append((entry.item, str(entry.qty), str(entry.unit_price_wan), role))
    result.append(
        ("单台机场拆件", "1", str(parts.single_fixed_dock_disassembled_parts_sum_wan), "part")
    )
    return tuple(result)


def agreement(item: Contract) -> Upload:
    """以业绩编号及签约日生成私桶测试件，保留原合同缺页，不填充未提供的证明。"""
    assert item.has_stamped_pages and item.has_date_page
    pages = [
        (item.code, "买卖双方盖章页", "双方已盖章"),
        (item.code, "合同签订日期：" + item.signed_date.isoformat()),
    ]
    if item.has_scope_page:
        pages.append((item.code, "供货范围页", f"{item.voltage_kv}kV输电线路无人机巡检系统"))
    return pdf("agreement", *pages)


def tender() -> Upload:
    """从脱敏条款生成双包 PDF。第二包限价是串包对照，合同日期由项目另行指定。"""
    public = (
        "第一章 招标公告",
        "3.1 资格要求：" + _term(317, "电磁兼容型式试验报告"),
        "3.3 同类业绩" + _term(48, "2023-01-01") + "起" + _term(48, "35kV") + _term(48, "2项"),
        "第三章 评标办法",
        "3.4 业绩评分基础1分每额外1项加" + _term(150, "0.5分"),
        "3.5 缺漏项金额≥" + _term(139, "15%") + "否决",
        "3.6 " + _term(161, "零整比") + "与配件价格",
    )
    package = (
        "标包 1",
        "第五章 供货要求",
        "2.5 ★最高投标限价" + _term(43, "488万元"),
        "5.1 *1 " + _term(194, "信创") + _term(195, "数据库软件") + "目录截图",
        "5.3 *3 " + _term(208, "兼容原生产智能监控系统") + "承诺与证明",
        "5.4 最大输入功率" + _term(230, "≤700W"),
        "5.5 最大抗风速度" + _term(246, "≥12m/s"),
        "5.6 外壳材质为" + _term(159, "铝合金"),
    )
    other = ("标包 2", "第五章 供货要求", "2.5 ★最高投标限价165万元")
    return pdf("matching", public, package, other)
