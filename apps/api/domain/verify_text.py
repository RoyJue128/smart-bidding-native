# 将成品独立抽取得到的有序内容与冻结快照逐位对比。比较项只保留位置和摘要。
# 缺证明即阻断；正文零变化不代替附件、字体和实际 PDF 核验。
import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, replace
from difflib import SequenceMatcher
from hashlib import sha256

from apps.api.domain.assembly import normalize
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Attachment, Comparison, Extraction, Layout, Page, Proof, Segment

RENDER_CHECKS = (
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
CHECKS = (*RENDER_CHECKS, "config", "font", "content")


def digest(payload: object) -> str:
    """返回稳定的快照摘要，拒绝非 JSON 数据。"""
    return sha256(
        json.dumps(payload, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def _hash(item: Segment | None) -> str:
    return sha256(normalize(item.text).encode()).hexdigest() if item else ""


def _counts(a: str, b: str) -> tuple[int, int]:
    if a == b:
        return 0, 0
    # 先剥离相同前后缀，避免长段落中单字改动重复扫描。大块替换按整块撤换记录。
    prefix = 0
    for left, right in zip(a, b, strict=False):
        if left != right:
            break
        prefix += 1
    tail = 0
    while tail < min(len(a), len(b)) - prefix and a[-tail - 1] == b[-tail - 1]:
        tail += 1
    a, b = a[prefix : len(a) - tail], b[prefix : len(b) - tail]
    common = 0
    if len(a) * len(b) <= 4_000_000:
        common = sum(
            m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
        )
    return len(b) - common, len(a) - common


def _compare(before: Segment | None, after: Segment | None) -> Comparison:
    item = before or after
    if item is None:
        raise BusinessError(Code.LAYOUT)
    added, deleted = _counts(
        normalize(before.text) if before else "", normalize(after.text) if after else ""
    )
    return Comparison(
        item.section, item.kind, item.row, item.column, _hash(before), _hash(after), added, deleted
    )


def _keys(parts: tuple[Segment, ...]) -> list[tuple[str, str, int, int]]:
    return [(p.section, p.kind, p.row, p.column) for p in parts]


def _pairs(
    before: tuple[Segment, ...], after: tuple[Segment, ...]
) -> Iterator[tuple[Segment | None, Segment | None]]:
    # 只跨过明确缺失或新增的位置，不重排两侧，避免漏一格导致后续所有格子误报。
    left, right = _keys(before), _keys(after)
    known, present = set(left), set(right)
    i = j = 0
    while i < len(left) and j < len(right):
        if left[i] not in present:
            yield before[i], None
            i += 1
        elif right[j] not in known:
            yield None, after[j]
            j += 1
        else:
            yield before[i], after[j]
            i += 1
            j += 1
    for missing in before[i:]:
        yield missing, None
    for extra in after[j:]:
        yield None, extra


def _same(left: Segment | None, right: Segment | None) -> bool:
    return (
        left is not None
        and right is not None
        and replace(left, text=normalize(left.text)) == replace(right, text=normalize(right.text))
    )


def _locator(ref: Attachment) -> str | None:
    if not re.fullmatch("[a-z0-9-]{1,64}", ref.section):
        return None
    if not all(type(n) is int and 1 <= n <= 9007199254740991 for n in (ref.asset, ref.revision)):
        return None
    if type(ref.page) is not int or not 1 <= ref.page <= 2000:
        return None
    return f"attachments:{ref.section}:{ref.asset}:{ref.revision}:{ref.page}"


def _locations(
    refs: tuple[Attachment, ...], scans: list[Attachment | None], wrong: set[Attachment]
) -> tuple[str, ...]:
    # 缺页后的正确引用不顺延报错。仅对两边实际存在的唯一引用检查相对顺序。
    counts = Counter(scans)
    common = {ref for ref in refs if counts[ref] == 1}
    wanted = [ref for ref in refs if ref in common]
    found = [ref for ref in scans if ref in common]
    wrong.update(ref for ref in refs if ref not in common)
    for expected, actual in zip(wanted, found, strict=False):
        if actual != expected:
            wrong.add(expected)
    return tuple(dict.fromkeys(key for ref in refs if ref in wrong and (key := _locator(ref))))


def _verified_pages(
    parts: tuple[Segment, ...], pages: tuple[Page, ...], refs: tuple[Attachment, ...]
) -> tuple[Page, ...]:
    allowed = set(refs)
    chapters = {s.section for s in parts}
    result = []
    for p in pages:
        if p.area == "attachment":
            if p.attachment in allowed and p.attachment and p.section == p.attachment.section:
                result.append(p)
            else:
                result.append(Page(p.number, "attachment"))
        else:
            result.append(Page(p.number, p.area, p.section if p.section in chapters else ""))
    return tuple(result)


def _pagination(pages: tuple[Page, ...]) -> bool:
    if not pages or pages[0].area != "cover" or not any(p.area == "body" for p in pages):
        return False
    inside = False
    for index, page in enumerate(pages, 1):
        if type(page.number) is not int or page.number != index:
            return False
        if page.area == "body" and page.attachment:
            return False
        if page.area == "cover" and (inside or page.section or page.attachment):
            return False
        inside = page.area != "cover"
    return True


def _pages(
    parts: tuple[Segment, ...], pages: tuple[Page, ...], refs: tuple[Attachment, ...]
) -> tuple[set[str], tuple[str, ...]]:
    wrong = set[Attachment]()
    order = {s.section: i for i, s in enumerate(parts) if s.kind == "heading"}
    failed = set[str]()
    if not _pagination(pages):
        failed.add("pagination")
    previous = -1
    scans = []
    for index, page in enumerate(pages, 1):
        if page.area == "cover":
            continue
        position = order.get(page.section, -1)
        if position < 0 or position < previous:
            failed.add("attachments" if page.area == "attachment" else "pagination")
            if page.attachment:
                wrong.add(page.attachment)
        if page.area == "body" and page.attachment is None:
            previous = position
            continue
        ref = page.attachment
        if page.area != "attachment" or previous < 0 or not ref or ref.section != page.section:
            failed.add("attachments")
        if ref and (ref.section != page.section or previous < 0 or page.number != index):
            wrong.add(ref)
        scans.append(ref)
        previous = position
    if tuple(scans) != refs or wrong:
        failed.add("attachments")
    return failed, _locations(refs, scans, wrong)


def _stamp(state: Layout, fonts: tuple[str, ...]) -> str:
    # 确认只推进项目版，不重新生成成品，按原排版任务和内容版本绑定。
    frozen = replace(
        state,
        revision=state.revision - int(state.status == "confirmed"),
        status="",
        proof=replace(state.proof, digest="") if state.proof else None,
    )
    return digest([asdict(frozen), fonts])


def verify(
    state: Layout,
    baseline: tuple[Segment, ...],
    refs: tuple[Attachment, ...],
    actual: Extraction,
    fonts: tuple[str, ...],
    *,
    final: bool = False,
) -> Layout:
    """生成绑定文档的核验结果。缺少成品拒绝，差异和缺证均保留为 blocked。"""
    if not state.docx or not state.pdf or not state.job or not baseline:
        raise BusinessError(Code.LAYOUT)
    required = set(RENDER_CHECKS)
    if final:
        required.remove("watermark")
        if "watermark" in actual.checks or not {"noDraft", "riskPage"}.issubset(actual.checks):
            raise BusinessError(Code.EXPORT)
    failures = required.difference(actual.checks)
    failed, locations = _pages(baseline, actual.pages, refs)
    failures.update(failed)
    if not state.config.show_seal_box:
        failures.add("seal")
    if actual.config != state.config:
        failures.add("config")
    if not actual.actual_font.strip() or any(
        actual.actual_font != font or state.config.font_label != font for font in fonts
    ):
        failures.add("font")
    entries = []
    for left, right in _pairs(baseline, actual.segments):
        entries.append(_compare(left, right))
        if not _same(left, right):
            failures.add("content")
    proof = Proof(
        "",
        tuple(entries),
        tuple(key for key in CHECKS if key in failures) + locations,
        actual.actual_font,
    )
    result = replace(
        state,
        proof=proof,
        pages=_verified_pages(baseline, actual.pages, refs),
        status="blocked" if failures else "ready",
    )
    return replace(result, proof=replace(proof, digest=_stamp(result, fonts)))


def attested(state: Layout, fonts: tuple[str, ...]) -> bool:
    """返回内容、版本依据、实际文件、核验细项及参数是否仍与原证明绑定。"""
    return bool(
        state.proof
        and state.docx
        and state.pdf
        and state.job
        and state.proof.digest == _stamp(state, fonts)
    )


def valid(state: Layout, baseline: tuple[Segment, ...], fonts: tuple[str, ...]) -> bool:
    """校验已持久化证明及每个位置的源摘要、零字差异和字体要求。缺证返回假。"""
    proof = state.proof
    if not proof or proof.failures or not baseline or state.status not in ("ready", "confirmed"):
        return False
    return (
        attested(state, fonts)
        and bool(proof.actual_font.strip())
        and all(proof.actual_font == font == state.config.font_label for font in fonts)
        and proof.comparisons == tuple(_compare(item, item) for item in baseline)
    )
