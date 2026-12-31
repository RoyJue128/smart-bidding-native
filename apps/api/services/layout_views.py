# 投影阶段五页面、证据与建议。私有文件地址、原件内容和未验证的旧结果不进入视图。
# 页面预览只接受当前版本的页码，核对实物且按请求者重新加水印。
import base64
from dataclasses import dataclass

from apps.api.domain.assembly import adjustment, initial
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Comparison, Layout, LayoutConfig, Page
from apps.api.domain.records import Database
from apps.api.domain.verify_text import CHECKS, attested
from apps.api.domain.workflow import Actor, Stage, States
from apps.api.services import layout, layout_files
from apps.api.services.audit import scoped
from apps.api.services.catalog import Tools
from apps.api.services.library_views import Image
from apps.api.services.uploads import PDF


@dataclass(frozen=True)
class Options:
    marginTop: str
    fontLabel: str
    lineHeight: str
    showSealBox: bool


@dataclass(frozen=True)
class Suggestion:
    source: str
    reason: str
    config: Options


@dataclass(frozen=True)
class Font:
    selected: str
    actual: str
    substituted: bool | None
    required: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class Check:
    key: str
    passed: bool


@dataclass(frozen=True)
class ProofView:
    proofId: str
    added: int
    deleted: int
    passed: bool
    failures: tuple[str, ...]
    comparisons: tuple[Comparison, ...]


@dataclass(frozen=True)
class Surface:
    number: int
    area: str
    section: str
    asset: int | None
    revision: int | None
    sourcePage: int | None


@dataclass(frozen=True)
class LayoutView:
    id: int
    revision: int
    package: str
    states: States
    status: str
    job: int | None
    config: Options
    suggestion: Suggestion | None
    font: Font
    pages: tuple[Surface, ...]
    checks: tuple[Check, ...]
    proof: ProofView | None


def _options(config: LayoutConfig) -> Options:
    return Options(config.margin_top, config.font_label, config.line_height, config.show_seal_box)


def _tip(config: LayoutConfig) -> Suggestion | None:
    suggested = adjustment(config)
    if suggested is None:
        return None
    return Suggestion(
        "local_rule",
        "参照 A4 默认版式，建议上边距 2.54 cm、行距 1.5 倍并保留签章位。请以招标文件为准。",
        _options(suggested),
    )


def _font(selected: str, actual: str, required: tuple[str, ...]) -> Font:
    substituted = selected != actual if actual else None
    if not actual:
        message = "尚无实际字体证据。"
    elif any(actual != name or selected != name for name in required):
        message = "实际字体不满足招标文件的硬性要求，请核对原厂字体后重新排版。"
    elif substituted:
        message = "实际使用替代字体，请核对招标文件的字体要求。"
    else:
        message = "实际字体与所选字体一致。"
    return Font(selected, actual, substituted, required, message)


def _page(p: Page) -> Surface:
    ref = p.attachment
    if not ref:
        return Surface(p.number, p.area, p.section, None, None, None)
    return Surface(p.number, p.area, p.section, ref.asset, ref.revision, ref.page)


def _proof(state: Layout) -> ProofView:
    proof = state.proof
    if not proof:
        raise BusinessError(Code.LAYOUT)
    items = proof.comparisons
    return ProofView(
        proof.digest,
        sum(i.added for i in items),
        sum(i.deleted for i in items),
        not proof.failures,
        proof.failures,
        items,
    )


def _complete(ctx: layout.Context) -> Layout:
    state = layout.current(ctx)
    if state and state.status == "blocked" and attested(state, ctx.fonts):
        return state
    return layout.checked(ctx)


def overview(db: Database, actor: Actor, project: int, revision: int) -> LayoutView:
    """返回当前版与可展开差异。失效时隐藏成果，越权和旧请求拒绝。"""
    with scoped(db, actor) as tx:
        ctx = layout.load(tx, project, revision, lock=False)
    state = layout.current(ctx)
    status = "stale" if ctx.old or ctx.states[4] is Stage.REVIEW else "empty"
    cfg = state.config if state else initial()
    job = None
    actual = ""
    proof = None
    pages: tuple[Surface, ...] = ()
    checks: tuple[Check, ...] = ()
    if state and state.status in ("processing", "rendering"):
        status, job = "processing", state.job
    elif state:
        state = _complete(ctx)
        status = state.status
        proof = _proof(state)
        actual = state.proof.actual_font if state.proof else ""
        pages = tuple(_page(p) for p in state.pages)
        checks = tuple(Check(key, key not in proof.failures) for key in CHECKS)
    return LayoutView(
        project,
        revision,
        ctx.book.package,
        ctx.states,
        status,
        job,
        _options(cfg),
        None if job else _tip(cfg),
        _font(cfg.font_label, actual, ctx.fonts),
        pages,
        checks,
        proof,
    )


def _authorize_page(state: Layout, page: int) -> None:
    if not 1 <= page <= len(state.pages) or state.pages[page - 1].number != page:
        raise BusinessError(Code.BAD)
    ref = state.pages[page - 1]
    if not state.proof or ref.area not in ("cover", "body", "attachment"):
        raise BusinessError(Code.LAYOUT)
    failed = state.proof.failures
    if "pagination" in failed or "watermark" in failed:
        raise BusinessError(Code.LAYOUT)
    if ref.area == "attachment" and ("attachments" in failed or not ref.attachment):
        raise BusinessError(Code.LAYOUT)


def preview(
    db: Database, actor: Actor, tools: Tools, project: int, revision: int, page: int
) -> Image:
    """读取已授权草稿页并加账号水印。缺实物、非法页号、内容发生变化均拒绝。"""
    with scoped(db, actor) as tx:
        state = _complete(layout.load(tx, project, revision, lock=False))
    _authorize_page(state, page)
    if not tools.documents or not actor.alias.strip():
        raise BusinessError(Code.OFFLINE)
    content = layout_files.read(tools.storage, actor, state.pdf, PDF)
    image = tools.documents.preview(content, PDF, page, actor.alias)
    if not isinstance(image, bytes) or not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BusinessError(Code.OFFLINE)
    with scoped(db, actor) as tx:
        if _complete(layout.load(tx, project, revision, lock=False)) != state:
            raise BusinessError(Code.STALE)
    return Image(project, revision, page, base64.b64encode(image).decode("ascii"))
