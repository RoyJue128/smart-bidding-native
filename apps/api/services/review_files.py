# 终审重读输入、草稿和成品，全部在事务外运行。输入原件、阶段五水印稿和成品清单分别绑定。
# 无论选择几种格式，都要重新验证双格式、风险首页和零字差异。只保存选择的成品。
from dataclasses import dataclass, replace
from uuid import uuid4

from apps.api.domain.authoring import Author
from apps.api.domain.authoring import Issue as Prompt
from apps.api.domain.consistency import scan
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Attachment, Renderer
from apps.api.domain.library import Storage
from apps.api.domain.online import Online
from apps.api.domain.review import Finalizer, Issue, Publication, Report, Reviewer
from apps.api.domain.verify_text import verify
from apps.api.domain.waivers import counts, notices
from apps.api.domain.workflow import Actor
from apps.api.services import layout, layout_files
from apps.api.services.library_lease import LeaseWatch
from apps.api.services.review_state import Context
from apps.api.services.screening import Screening
from apps.api.services.skill_calls import Summary
from apps.api.services.uploads import PDF, WORD

MIMES = {"docx": WORD, "pdf": PDF}


@dataclass(frozen=True)
class Tools:
    storage: Storage
    renderer: Renderer | None
    author: Author | None
    reviewer: Reviewer | None
    finalizer: Finalizer | None
    online: Online | None = None
    screening: Screening | None = None


@dataclass(frozen=True)
class Source:
    docx: bytes
    refs: tuple[Attachment, ...]


def inspect(ctx: Context, actor: Actor, tools: Tools, watch: LeaseWatch) -> Source:
    """读取已确认的两件草稿及全部绑定原件，重做零差异证明。原件、字体或分页变化拒绝。"""
    frozen = ctx.frozen
    state = layout.checked(frozen)
    if not tools.renderer:
        raise BusinessError(Code.OFFLINE)
    storage = tools.storage
    docx = layout_files.read(storage, actor, state.docx, WORD)
    pdf = layout_files.read(storage, actor, state.pdf, PDF)
    refs = tuple(a.ref for a in layout_files.originals(storage, actor, frozen.sources))
    watch.check()
    actual = tools.renderer.inspect(docx, pdf)
    prior = replace(state, revision=state.revision - 1)
    result = verify(prior, frozen.parts, refs, actual, frozen.fonts)
    if result != replace(prior, status="ready"):
        raise BusinessError(Code.LAYOUT)
    return Source(docx, refs)


def _hints(issues: tuple[Issue, ...], author: Author | None) -> tuple[Issue, ...]:
    marked = [i for i in issues if i.risk != "green" and i.kind in ("placeholders", "consistency")]
    if not marked:
        return issues
    if not author:
        raise BusinessError(Code.OFFLINE)
    prompts = tuple(
        Prompt("missing" if i.kind == "placeholders" or i.risk == "amber" else "conflict", f"p{n}")
        for n, i in enumerate(marked, 1)
    )
    hints = author.scan(prompts)
    if len(hints) != len(marked) or any(not h.strip() or len(h) > 1200 for h in hints):
        raise BusinessError(Code.OFFLINE)
    result = {i.id: h for i, h in zip(marked, hints, strict=True)}
    return tuple(replace(i, hint=result.get(i.id, "")) for i in issues)


def assess(ctx: Context, state: Report, tools: Tools) -> Report:
    """将规则判定与技能建议分开。只传同序类别代号和匿名统计，适配不完整抛 OFFLINE。"""
    if not tools.reviewer:
        raise BusinessError(Code.OFFLINE)
    issues = _hints(scan(ctx.data), tools.author)
    result = replace(state, status="ready", issues=issues)
    brief = tools.reviewer.brief(counts(result))
    if not brief.strip() or len(brief) > 1200:
        raise BusinessError(Code.OFFLINE)
    fallback = isinstance(tools.reviewer, Summary) and bool(tools.reviewer.run.recovery.parts)
    return replace(result, brief=brief, fallback=fallback)


def prepare(
    ctx: Context, state: Report, source: Source, actor: Actor, tools: Tools, watch: LeaseWatch
) -> tuple[tuple[Publication, bytes], ...]:
    """生成双格式并独立验收。原件有变化、内容不符或仍有水印时不产生待交付清单。"""
    if not tools.finalizer:
        raise BusinessError(Code.OFFLINE)
    reasons = notices(state)
    raw = tools.finalizer.finalize(source.docx, reasons)
    files = {"docx": raw.docx, "pdf": raw.pdf}
    artifacts = {
        k: layout_files.artifact(f"orgs/{actor.org}/{uuid4().hex}", v, MIMES[k])
        for k, v in files.items()
    }
    base = layout.checked(ctx.frozen)
    if not base.docx or not base.pdf or not base.proof:
        raise BusinessError(Code.LAYOUT)
    if base.docx.digest == artifacts["docx"].digest or base.pdf.digest == artifacts["pdf"].digest:
        raise BusinessError(Code.EXPORT)
    watch.check()
    actual = tools.finalizer.inspect(raw.docx, raw.pdf, reasons)
    final = replace(base, docx=artifacts["docx"], pdf=artifacts["pdf"])
    result = verify(final, ctx.frozen.parts, source.refs, actual, ctx.frozen.fonts, final=True)
    if result.status != "ready" or actual.actual_font != base.proof.actual_font:
        raise BusinessError(Code.EXPORT)
    return tuple((Publication(k, artifacts[k]), files[k]) for k in state.formats)


def read(storage: Storage, actor: Actor, pub: Publication) -> bytes:
    """按已授权的正式清单提取并复核字节和摘要。失效或缺件抛 EXPORT。"""
    try:
        return layout_files.read(storage, actor, pub.artifact, MIMES[pub.format])
    except BusinessError as error:
        if error.code in (Code.LAYOUT, Code.SIZE):
            raise BusinessError(Code.EXPORT) from None
        raise
