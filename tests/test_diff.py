# 阶段五逐位比对输入以人工确认正文为准。提取侧独立构造，覆盖空白、位置与页绑定。
# 以下纯领域样例不代替实际文档转换和字体核验。
from dataclasses import replace

import pytest

from apps.api.domain.assembly import required_fonts, segments
from apps.api.domain.authoring import Book, Node, Section
from apps.api.domain.layouts import (
    Artifact,
    Attachment,
    Extraction,
    Layout,
    LayoutConfig,
    Page,
    Segment,
)
from apps.api.domain.tenders import Clause, Line, Tender
from apps.api.domain.verify_text import valid, verify

CONTENT = (
    Segment("a", "heading", 0, 0, "标题"),
    Segment("a", "paragraph", 1, 0, " 段一 "),
    Segment("a", "paragraph", 2, 0, "段二"),
    Segment("a", "paragraph", 3, 0, ""),
    Segment("t", "heading", 0, 0, "报价"),
    Segment("t", "cell", 1, 1, "3.00"),
    Segment("t", "cell", 1, 2, ""),
)
REF = Attachment("a", 4, 2, 1, "d" * 64)
PAGES = (
    Page(1, "cover"),
    Page(2, "body", "a"),
    Page(3, "attachment", "a", REF),
    Page(4, "body", "t"),
)
EVIDENCE = (
    "a4",
    "styles",
    "seal",
    "toc",
    "templates",
    "pagination",
    "attachments",
    "watermark",
    "glyphs",
    "amounts",
    "pdfText",
)
EXTRACT = Extraction(CONTENT, PAGES, EVIDENCE, "NotoSerifCJKjp-Regular-VKana", LayoutConfig())
STATE = Layout(
    1,
    7,
    "2",
    "a" * 64,
    LayoutConfig(),
    "rendering",
    8,
    Artifact("one", "b" * 64, 22),
    Artifact("two", "c" * 64, 13),
)


def test_baseline_keeps_empty_cells_and_orders_templates_first() -> None:
    book = Book(
        1,
        1,
        "2",
        "basis",
        (Node("t", "", "报价", mode="details"), Node("a", "", "标题", mode="template")),
        (Section("t", 1, "3.00｜", "不采用", True), Section("a", 1, " 段一 \r\n段二\r", "", True)),
    )
    assert segments(book) == CONTENT


@pytest.mark.parametrize(
    "changed,index",
    [
        (CONTENT[:1] + (replace(CONTENT[1], text=" 段 "),) + CONTENT[2:], 1),
        (CONTENT[:1] + (replace(CONTENT[1], text="段一"),) + CONTENT[2:], 1),
        (CONTENT[:1] + (CONTENT[2], CONTENT[1]) + CONTENT[3:], 1),
        (CONTENT[:3] + CONTENT[4:], 3),
        (CONTENT[:-2] + (replace(CONTENT[-2], text="3.01"), CONTENT[-1]), 5),
        (CONTENT[:-1], 6),
        (CONTENT + (CONTENT[-1],), 7),
    ],
)
def test_locate_invalid_text(changed: tuple[Segment, ...], index: int) -> None:
    state = verify(STATE, CONTENT, (REF,), replace(EXTRACT, segments=changed), ())
    assert state.status == "blocked" and state.proof
    assert "content" in state.proof.failures
    mismatch = state.proof.comparisons[index]
    assert mismatch.before != mismatch.after
    assert mismatch.section == ("a" if index < 4 else "t")
    if index == 5:
        assert (mismatch.row, mismatch.column, mismatch.added, mismatch.deleted) == (1, 1, 1, 1)
    assert not valid(state, CONTENT, ())


@pytest.mark.parametrize(
    "pages",
    [
        PAGES[:2] + (Page(3, "body", "t"),),
        PAGES[:2] + (replace(PAGES[2], attachment=replace(REF, revision=1)),) + PAGES[3:],
        PAGES[:2] + (replace(PAGES[2], attachment=replace(REF, digest="a" * 64)),) + PAGES[3:],
        PAGES[:2] + (Page(3, "body", "t"), replace(PAGES[2], number=4)),
    ],
)
def test_missing_wrong_or_misplaced_scan(pages: tuple[Page, ...]) -> None:
    state = verify(STATE, CONTENT, (REF,), replace(EXTRACT, pages=pages), ())
    assert state.status == "blocked" and state.proof and "attachments" in state.proof.failures


def test_font_binding_and_absent_evidence() -> None:
    good = verify(STATE, CONTENT, (REF,), EXTRACT, ())
    assert good.status == "ready" and valid(good, CONTENT, ())
    assert not valid(replace(good, config=LayoutConfig("2.20")), CONTENT, ())
    assert not valid(replace(good, pdf=Artifact("x", "e" * 64, 3)), CONTENT, ())
    for actual in ("", EXTRACT.actual_font):
        blocked = verify(STATE, CONTENT, (REF,), replace(EXTRACT, actual_font=actual), ("宋体",))
        assert blocked.status == "blocked" and blocked.proof and "font" in blocked.proof.failures
    for key in EVIDENCE:
        missing = replace(EXTRACT, checks=tuple(x for x in EVIDENCE if x != key))
        result = verify(STATE, CONTENT, (REF,), missing, ())
        assert result.status == "blocked" and result.proof and key in result.proof.failures


def test_only_confirmed_body_font_obligations() -> None:
    line = Line("1", "原文", "章", "1", 1, None)
    rule = Clause(
        "c",
        2,
        line,
        "format",
        "a",
        "100",
        "red",
        True,
        False,
        "local",
        "投标文件正文必须使用宋体",
        True,
    )
    clauses = (
        rule,
        replace(rule, text="正文须采用仿宋"),
        replace(rule, text="正文字体为黑体"),
        replace(rule, text="标题必须采用黑体"),
        replace(rule, text="正文可使用黑体"),
    )
    assert required_fonts(Tender(1, 1, "ready", (), package="2", clauses=clauses)) == (
        "宋体",
        "仿宋",
        "黑体",
    )
    others = (
        replace(rule, confirmed=False),
        replace(rule, line=replace(line, package="1")),
        *clauses[3:],
    )
    assert not required_fonts(Tender(1, 1, "ready", (), package="2", clauses=others))


def test_attachment_locator_uses_only_frozen_origin() -> None:
    foreign = Attachment("foreign", 999, 8, 47, "a" * 64)
    for pages in (PAGES[:2], (*PAGES[:2], Page(3, "attachment", "foreign", foreign))):
        result = verify(STATE, CONTENT, (REF,), replace(EXTRACT, pages=pages), ())
        assert result.proof and result.proof.failures == ("attachments", "attachments:a:4:2:1")
        assert "foreign" not in str(result.proof.failures)
    expected = replace(EXTRACT, checks=tuple(x for x in EVIDENCE if x != "attachments"))
    blocked = verify(STATE, CONTENT, (REF,), expected, ())
    assert blocked.proof and blocked.proof.failures == ("attachments",)


def test_proof_only_survives_its_own_confirmation() -> None:
    ready = verify(STATE, CONTENT, (REF,), EXTRACT, ())
    assert valid(replace(ready, status="confirmed", revision=8), CONTENT, ())
    assert not valid(replace(ready, revision=8), CONTENT, ())
    assert not valid(replace(ready, status="confirmed", revision=9), CONTENT, ())
    assert not valid(replace(ready, job=99), CONTENT, ())
    assert not valid(replace(ready, package="3"), CONTENT, ())


def test_missing_image_does_not_echo_unverified_identifiers() -> None:
    for chapter in ("UPPER_1", "a", "a:3"):
        ref = replace(REF, section=chapter)
        unproved = Page(3, "attachment", "unverified", None)
        pages = (*PAGES[:2], unproved, PAGES[-1])
        result = verify(STATE, CONTENT, (ref,), replace(EXTRACT, pages=pages), ())
        assert result.pages[2] == Page(3, "attachment")
        assert result.proof and result.proof.failures[0] == "attachments"
        if chapter == "a":
            assert result.proof.failures == ("attachments", "attachments:a:4:2:1")
        else:
            assert result.proof.failures == ("attachments",)


def test_missing_first_scan_does_not_mislabel_later_pages() -> None:
    second = replace(REF, page=2)
    pages = (*PAGES[:2], Page(3, "attachment", "a", second), PAGES[-1])
    state = verify(STATE, CONTENT, (REF, second), replace(EXTRACT, pages=pages), ())
    assert state.proof and state.proof.failures == ("attachments", "attachments:a:4:2:1")


def test_missing_middle_cell_does_not_shift_following_cells() -> None:
    changed = replace(EXTRACT, segments=CONTENT[:-2] + CONTENT[-1:])
    result = verify(STATE, CONTENT, (REF,), changed, ())
    assert result.proof and result.status == "blocked"
    missing, kept = result.proof.comparisons[-2:]
    assert missing.after == "" and missing.deleted == 4 and missing.column == 1
    assert kept.before == kept.after != "" and kept.column == 2


def test_style_flags_and_body_font_outside_menu() -> None:
    line = Line("1", "原文", "章", "1", 1, None)
    clause = Clause(
        "c",
        2,
        line,
        "format",
        "a",
        "100",
        "red",
        True,
        False,
        "local",
        "投标文件正文必须使用楷体",
        True,
    )
    fonts = required_fonts(Tender(1, 1, "ready", (), package="2", clauses=(clause,)))
    assert fonts == ("楷体",)
    for extracted in (EXTRACT, replace(EXTRACT, actual_font="楷体")):
        result = verify(STATE, CONTENT, (REF,), extracted, fonts)
        assert result.proof and "font" in result.proof.failures
    bad = verify(STATE, CONTENT, (REF,), replace(EXTRACT, config=LayoutConfig("3.00")), ())
    assert bad.proof and bad.proof.failures == ("config",)
