"""核对冻结输入、装配实参、真实私桶文件、检查项和页面回执。
仅比较授权栈内的合成数据，输出限定为数量和从正文中核验的字体名。
"""

from collections.abc import Callable
from hashlib import sha256

from tests.m2.service import Group
from tests.m2.wire import check_footer, denied
from tests.m3.wire import route
from tests.m6.access import ALT, DEFAULT, blocked
from tests.m6.attachments import denied_pages, failures
from tests.m6.baseline import LINE_ONE, Baseline, verified
from tests.m6.damage import drop_cell, drop_page, reorder, rewrite, typo, wrong_image
from tests.m6.jobs import payload, stored
from tests.m6.pdf import Evidence, verify_pdf
from tests.m6.probe import Fault, Observed
from tests.m6.wire import EXPORT, View, check_proof, done, download, draft, preview, submit

CHECKS = {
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
    "config",
    "font",
    "content",
}


def physical(group: Group, probe: Observed, base: Baseline, item: View) -> Evidence:
    """交叉验证 PDF、DOCX、页面、存储证明及复读结果，硬性字体失败时仍核实内容。"""
    state = stored(group, item)
    check_proof(item, state)
    assert state.docx and state.pdf and item.proof
    source = probe.sources[-1]
    extracted = probe.results[-1]
    assert source.segments == base.segments == extracted.segments
    assert source.originals == base.originals and state.pages == extracted.pages
    assert source.config == state.config == extracted.config
    assert item.proof.added == item.proof.deleted == 0
    docx = payload(group, state.docx)
    evidence = verify_pdf(base, state, docx, payload(group, state.pdf))
    assert evidence.font == item.font.actual == extracted.actual_font
    assert item.font.substituted and item.font.selected != item.font.actual
    assert ("硬性要求" if item.font.required else "替代") in item.font.message
    assert {check.key for check in item.checks} == CHECKS
    if item.status in {"ready", "confirmed"}:
        assert (item.states[4] == "confirmed") == (item.status == "confirmed")
        verified(base, state)
        assert not item.font.required and all(check.passed for check in item.checks)
    else:
        assert item.status == "blocked" and item.font.required == ["宋体"]
        assert "font" in item.proof.failures and item.font.selected == "宋体"
        assert not next(c.passed for c in item.checks if c.key == "font")
    return evidence


def export(group: Group, item: View) -> None:
    """二次确认前后分别发起请求，下载的文档必须就是已逐页核对过的版本。"""
    for area in ("cover", "body", "attachment"):
        page = next(p for p in item.pages if p.area == area)
        check_footer(preview(group, item, page.number), "内部管理员", page.number)
    docx = stored(group, item).docx
    assert docx
    denied(group.first.post(route(item, EXPORT), json=draft(item, False)), 422, "INVALID_REQUEST")
    assert download(group, item) == payload(group, docx)


def missing(group: Group, probe: Observed, item: View, fault: Fault) -> View:
    """先确认生产提取器取得证据，再仅撤去一个字段，检验服务拒绝缺证。"""
    assert fault in {"font", "config", "pagination", "watermark"}
    probe.fault = fault
    try:
        output = done(group, submit(group, item, ALT if item.config != ALT else DEFAULT), "blocked")
    finally:
        probe.fault = ""
    assert probe.results[-1].config and probe.results[-1].actual_font
    check_proof(output, stored(group, output))
    assert output.proof and fault in output.proof.failures
    assert not next(check.passed for check in output.checks if check.key == fault)
    if fault in {"pagination", "watermark"}:
        denied_pages(group, output, output.pages)
    if fault == "font":
        assert not output.font.actual and output.font.substituted is None
    blocked(group, output)
    return output


def _position(base: Baseline, item: View, alter: Callable[[bytes], bytes]) -> None:
    assert item.proof
    changed = [p for p in item.proof.comparisons if p.before != p.after]
    if alter in {drop_page, wrong_image}:
        first = base.originals[0].ref
        marker = f"attachments:{first.section}:{first.asset}:{first.revision}:{first.page}"
        assert "attachments" in item.proof.failures
        assert [f for f in item.proof.failures if f.startswith("attachments:")] == [marker]
        return
    assert changed and "content" in item.proof.failures
    if alter is drop_cell:
        cell = next(part for part in base.segments if "计价范围" in part.text)
        assert any(
            (p.section, p.row, p.column) == (cell.section, cell.row, cell.column) for p in changed
        )
        return
    assert {p.section for p in changed} == {base.key}
    assert {p.row for p in changed} == ({1, 3} if alter is reorder else {1})
    assert all(p.kind == "paragraph" and p.column == 0 for p in changed)
    if alter is typo:
        [pair] = changed
        assert pair.added == pair.deleted == 1
        assert pair.before == sha256(LINE_ONE.encode()).hexdigest()
        assert pair.after == sha256(LINE_ONE.replace("首段", "末段").encode()).hexdigest()


def damaged(
    group: Group, probe: Observed, base: Baseline, item: View, alter: Callable[[bytes], bytes]
) -> View:
    """在生成后、存储前只更改 DOCX，转换与复验仍使用实际适配器。"""
    assert alter in {typo, reorder, drop_cell, drop_page, wrong_image}
    count = probe.modified
    probe.modify = lambda content: rewrite(content, alter)
    try:
        output = done(group, submit(group, item, ALT if item.config != ALT else DEFAULT), "blocked")
    finally:
        probe.modify = None
    assert probe.modified == count + 1
    check_proof(output, stored(group, output))
    _position(base, output, alter)
    if alter in {drop_page, wrong_image}:
        failures(group, output, base, wrong=alter is wrong_image)
    blocked(group, output)
    return output
