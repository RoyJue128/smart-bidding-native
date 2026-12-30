"""为 M0 生成内存中的三页定位参照，原始内容不写到磁盘或日志。
仅解释整行分隔符，样本其余字符均按普通文本排版，不执行 Markdown。
"""

import os
import re
import secrets
import socket
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from textwrap import wrap

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample_data/tender_sample_01.md"
WIDTH, HEIGHT = 1000, 1400
FIRST_ROW, ROW_HEIGHT = 140, 70
LINE_WIDTH = 58
FONT_SIZE = 13


@pytest.fixture(scope="session")
def sample_pages() -> tuple[tuple[int, ...], ...]:
    pages: list[list[int]] = [[]]
    for number, line in enumerate(SAMPLE.read_text(encoding="utf-8").splitlines(), 1):
        if line == "---":
            pages.append([])
        else:
            pages[-1].append(number)
    return tuple(tuple(page) for page in pages)


def _ink_bounds(pixels: bytes, top: int) -> tuple[float, ...]:
    ink = [index for index, shade in enumerate(pixels) if shade < 255]
    assert ink, "预标行未在本地参照页中显示"
    columns = [index % WIDTH for index in ink]
    return (
        min(columns) / WIDTH,
        (top + ink[0] // WIDTH) / HEIGHT,
        (max(columns) + 1) / WIDTH,
        (top + ink[-1] // WIDTH + 1) / HEIGHT,
    )


def _render(lines: list[str], numbers: tuple[int, ...]) -> dict[int, tuple[float, ...]]:
    import pymupdf

    # 分隔符后常有 Markdown 空行，页首空白不占正文行，保留原文件行号。
    while numbers and not lines[numbers[0] - 1].strip():
        numbers = numbers[1:]
    bounds: dict[int, tuple[float, ...]] = {}
    make_document: Callable[[], pymupdf.Document] = pymupdf.open
    with make_document() as document:
        page = document.new_page(width=WIDTH, height=HEIGHT)
        for row, number in enumerate(numbers):
            top = FIRST_ROW + ROW_HEIGHT * row
            for offset, fragment in enumerate(wrap(lines[number - 1], LINE_WIDTH)):
                baseline = top + 25 + 18 * offset
                assert baseline < top + ROW_HEIGHT, "参照页需调整换行间距"
                page.insert_text((92, baseline), fragment, fontname="china-s", fontsize=FONT_SIZE)
        # 从栅格结果取实际墨迹范围，防止文本溢出仍被布局元数据判定成功。
        pixels = page.get_pixmap(colorspace=pymupdf.csGRAY).samples
        for row, number in enumerate(numbers):
            if lines[number - 1].strip():
                top = FIRST_ROW + ROW_HEIGHT * row
                band = pixels[top * WIDTH : (top + ROW_HEIGHT) * WIDTH]
                bounds[number] = _ink_bounds(band, top)
    return bounds


@pytest.fixture(scope="session")
def reference_pages(
    sample_pages: tuple[tuple[int, ...], ...],
) -> tuple[dict[int, tuple[float, ...]], ...]:
    lines = SAMPLE.read_text(encoding="utf-8").splitlines()
    return tuple(_render(lines, numbers) for numbers in sample_pages)


LOCAL = "127.0.0.1"
EXCLUDED_PORTS = {3000, 3737, 5003, 8080, 8443, 55432}
TEST_ORIGIN = "http://127.0.0.1:8101"


def _application(
    origin: str,
    session: str,
    web_root: Path | None = None,
    *,
    org: str = "org-01",
    stage: int = 1,
    alternate: str | None = None,
) -> FastAPI:
    from apps.api.clients.documents.preview import LocalPreview
    from apps.api.domain.anchors import MemberSession
    from apps.api.main import create_app

    member = MemberSession(
        org_id=org, alias="M0-A", expires_at=datetime.now(UTC) + timedelta(minutes=5), active=True
    )
    previews = LocalPreview.from_sample(
        org_id="org-01", project_id="project-01", revision=1, stage=stage, confirmed_through=0
    )
    sessions = {session: member}
    if alternate:
        sessions[alternate] = MemberSession(
            org_id=org, alias="M0-B", expires_at=member.expires_at, active=True
        )
    return create_app(sessions=sessions, previews=previews, origin=origin, web_root=web_root)


@pytest.fixture
def anonymous() -> Iterator[TestClient]:
    with TestClient(
        _application(TEST_ORIGIN, secrets.token_hex(32)), base_url=TEST_ORIGIN
    ) as client:
        yield client


@pytest.fixture
def member() -> Iterator[TestClient]:
    session = secrets.token_hex(32)
    with TestClient(_application(TEST_ORIGIN, session), base_url=TEST_ORIGIN) as client:
        client.cookies.set("session", session)
        client.headers["Origin"] = TEST_ORIGIN
        yield client


@pytest.fixture
def second_member() -> Iterator[TestClient]:
    # 在同一应用实例内换账号，复用缓存时也必须重新绘制水印。
    first, second = secrets.token_hex(32), secrets.token_hex(32)
    app = _application(TEST_ORIGIN, first, alternate=second)
    with TestClient(app, base_url=TEST_ORIGIN) as client:
        client.headers["Origin"] = TEST_ORIGIN
        client.cookies.set("session", first)
        for anchor in ("anchor-01", "anchor-02"):
            response = client.get(
                "/api/projects/project-01/previews", params={"anchorId": anchor, "revision": 1}
            )
            assert response.status_code == 200
        client.cookies.set("session", second)
        yield client


@pytest.fixture
def isolated_api(
    request: pytest.FixtureRequest,
) -> Iterator[tuple[TestClient, Callable[[str], None]]]:
    context = request.getfixturevalue("context")
    session = secrets.token_hex(32)
    app = _application(
        TEST_ORIGIN,
        session,
        org="org-02" if context == "other_org" else "org-01",
        stage=2 if context == "stage_conflict" else 1,
    )
    with TestClient(app, base_url=TEST_ORIGIN) as client:
        if context != "anonymous":
            client.cookies.set("session", session)

        def invoke(tool: str) -> None:
            app.state.preview_service.preview(
                session_id=None if context == "anonymous" else session,
                project_id="project-01",
                anchor_id="anchor-01",
                revision=1,
                tool=tool,
            )

        yield client, invoke


class _LocalServer(uvicorn.Server):
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if not self.started or not sockets:
            raise RuntimeError("本地预览未启动")
        print(f"http://{LOCAL}:{sockets[0].getsockname()[1]}", flush=True)


def _serve_preview() -> None:
    # 进程内只接受本轮随机夹具，避免认证材料进入参数、环境或临时文件。
    session = sys.stdin.buffer.read(65)
    if not re.fullmatch(rb"[a-f0-9]{64}", session):
        raise ValueError("测试管道输入无效")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((LOCAL, 0))
        port = listener.getsockname()[1]
        if port in EXCLUDED_PORTS:
            raise RuntimeError("系统分配的端口被保留，请重新启动隔离夹具")
        origin = f"http://{LOCAL}:{port}"
        stage = {"preview": 1, "stage_conflict": 2}[os.environ["M0_FIXTURE"]]
        app = _application(origin, session.decode("ascii"), ROOT / "apps/web/dist", stage=stage)
        config = uvicorn.Config(
            app, host=LOCAL, port=port, access_log=False, log_config=None, log_level="critical"
        )
        _LocalServer(config).run(sockets=[listener])


if __name__ == "__main__":
    _serve_preview()
