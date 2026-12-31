# 验证逐章清洗、无证据拒绝和状态过滤。
# 只使用合成片段，不连接嵌入模型或存储服务。
from dataclasses import replace

from apps.api.domain.clean_blocks import clean, eligible
from apps.api.domain.library import Block, Entry


def test_redaction() -> None:
    pages = (
        "第一章 实施方案\n甲方：示例甲公司\n项目名称：旧项目\n项目编号：OLD-001\n"
        "投标报价：100万元\n2024年1月2日\n按期交付并提供培训。",
        "第二章 售后\n提供现场服务。",
    )
    blocks = clean(pages, "旧项目", "OLD-001")
    text = str(blocks)
    assert len(blocks) == 2 and blocks[0].page == 1 and blocks[1].page == 2
    assert all(word not in text for word in ("示例甲公司", "旧项目", "OLD-001", "100万", "2024年"))
    assert "培训" in text and "现场服务" in text and "【" in text


def test_unknown_legacy_data() -> None:
    for page in (
        "",
        "甲方：",
        "旧客户有限公司承担交付。",
        "联络 test@example.com",
        "按 8,000.00 元执行。",
    ):
        assert not clean((page,), "项目甲", "A-01")


def test_only_verified_current_blocks() -> None:
    item = Entry(
        "history",
        "标题",
        "application/pdf",
        status="ready",
        sanitized=True,
        blocks=(Block("第1章", "培训", 1),),
    )
    assert eligible(item)
    assert not eligible(replace(item, sanitized=False))
    assert not eligible(replace(item, blocks=()))
    for state in ("processing", "pending_review", "indexing", "blocked"):
        assert not eligible(replace(item, status=state))


def test_pages_remain_traceable() -> None:
    blocks = clean(("第一章 交付\n现场验收。", "提供培训。", "第二章 售后\n提供支持。"), "样例", "")
    assert [(b.chapter, b.page) for b in blocks] == [("第1章", 1), ("第1章", 2), ("第2章", 3)]


def test_repeated_entities_do_not_survive() -> None:
    blocks = clean(
        (
            "第一章 交付\n甲方：示例单位\n项目名称：旧工程\n项目编号：TEST-001\n"
            "为示例单位完成旧工程与TEST-001的验收。",
        ),
        "合成标题",
        "",
    )
    assert blocks and all(term not in blocks[0].text for term in ("示例单位", "旧工程", "TEST-001"))
    assert "【项目名称】" in blocks[0].text


def test_ambiguous_identifiers_stay_out() -> None:
    for raw in ("请向收货人联络，编号为 AB123。", "采购单位：未核清名称\n提供服务。", "报价另议。"):
        assert not clean((raw,), "未知", "")
