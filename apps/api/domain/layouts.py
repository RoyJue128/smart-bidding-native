# 定义阶段五私有快照与离线文档适配边界。原件和成品字节只在受控调用中传递。
# 工作版本、对象键及证明仅供服务端持久化，不能作为外部接口直接返回。
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from apps.api.domain.authoring import Authoring
from apps.api.domain.workflow import States

WATERMARK = "草稿-仅供内部核对"
LAYOUT_JOB = "layout_render"


@dataclass(frozen=True)
class LayoutConfig:
    margin_top: str = "2.54"
    font_label: str = "宋体"
    line_height: str = "1.5"
    show_seal_box: bool = True


@dataclass(frozen=True)
class Segment:
    section: str
    kind: str
    row: int
    column: int
    text: str


@dataclass(frozen=True)
class Attachment:
    section: str
    asset: int
    revision: int
    page: int
    digest: str


@dataclass(frozen=True)
class Original:
    ref: Attachment
    mime: str
    content: bytes


@dataclass(frozen=True)
class Assembly:
    title: str
    code: str
    package: str
    config: LayoutConfig
    segments: tuple[Segment, ...]
    originals: tuple[Original, ...]


@dataclass(frozen=True)
class Page:
    number: int
    area: str
    section: str = ""
    attachment: Attachment | None = None


@dataclass(frozen=True)
class Extraction:
    segments: tuple[Segment, ...]
    pages: tuple[Page, ...]
    checks: tuple[str, ...]
    actual_font: str = ""
    config: LayoutConfig | None = None


class Renderer(Protocol):
    def assemble(self, source: Assembly) -> bytes: ...
    def render(self, docx: bytes) -> bytes: ...
    def inspect(self, docx: bytes, pdf: bytes) -> Extraction: ...


@dataclass(frozen=True)
class Artifact:
    key: str
    digest: str
    size: int


@dataclass(frozen=True)
class Comparison:
    section: str
    kind: str
    row: int
    column: int
    before: str
    after: str
    added: int
    deleted: int


@dataclass(frozen=True)
class Proof:
    digest: str
    comparisons: tuple[Comparison, ...]
    failures: tuple[str, ...]
    actual_font: str = ""


@dataclass(frozen=True)
class Layout:
    project: int
    revision: int
    package: str
    basis: str
    config: LayoutConfig
    status: str = "processing"
    job: int | None = None
    docx: Artifact | None = None
    pdf: Artifact | None = None
    pages: tuple[Page, ...] = ()
    proof: Proof | None = None


@runtime_checkable
class Layouts(Authoring, Protocol):
    def layout(self, project: int, lock: bool = False) -> Layout | None: ...
    def save_layout(self, state: Layout, states: States, request: UUID | None = None) -> Layout: ...
    def renew_layout_job(self, identifier: int, revision: int) -> None: ...
