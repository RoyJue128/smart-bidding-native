"""本机脱敏计时，使用单调时钟和整数纳秒，分开统计解析、进度和三项规则计算。
仅代表本次回环临时栈的指定输入，不代表目标环境或容量验证。
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from time import monotonic_ns

import httpx

from apps.api.clients.documents.assemble import LocalRenderer
from apps.api.clients.documents.split import LocalTenders
from apps.api.domain.consistency import scan
from apps.api.domain.verify_text import verify
from apps.api.services import match_state, matching, review_state
from tests.m1.scenarios import JOBS, PROJECTS
from tests.m2.materials import PDF, Upload
from tests.m2.service import Group
from tests.m2.wire import Receipt, read
from tests.m3.materials import CLOSE
from tests.m3.wire import SCAN, route, upload, wait
from tests.m6.jobs import payload, stored
from tests.m7.prepare import Case
from tests.m7.wire import REVIEWS, Page
from tests.test_tender_documents import _main_pdf

MS = 1_000_000
BUDGET = 2_000 * MS
SAMPLES = 20


def p95(times: list[int]) -> int:
    """返回最近秩 95 分位值，空值和负耗时无效。"""
    if not times or min(times) < 0:
        raise ValueError("计时输入无效")
    return sorted(times)[(95 * len(times) - 1) // 100]


def parse(group: Group) -> tuple[int, int]:
    """分别记录 144 页纯文本解析和建项后首个可读取进度的毫秒数。"""
    content = _main_pdf()
    start = monotonic_ns()
    parsed = LocalTenders().split(content, PDF)
    duration = monotonic_ns() - start
    assert parsed.pages == 144 and duration <= 90_000 * MS
    body = upload(Upload("ref.pdf", PDF, content), title="受控重分页计时", deadline=CLOSE)
    begin = monotonic_ns()
    ticket = read(group.first.post(PROJECTS, json=body), Receipt, 202)
    job = group.first.get(f"{JOBS}/{ticket.job}")
    progress = monotonic_ns() - begin
    assert job.status_code == 200 and type(job.json()["progress"]) is int
    assert progress <= 10_000 * MS
    wait(group.first, ticket, SCAN)
    return duration // MS, progress // MS


def interactions(group: Group, item: Page, workers: int) -> int:
    """同项目两成员从登录会话发起真实终审读请求，逐次配对后核算总样本 P95。"""
    assert workers in {1, 2}
    barrier = Barrier(workers, timeout=30)

    def measure(client: httpx.Client) -> list[int]:
        durations = []
        for _ in range(SAMPLES):
            barrier.wait()
            begin = monotonic_ns()
            reply = client.get(route(item, REVIEWS), params={"revision": item.revision})
            durations.append(monotonic_ns() - begin)
            assert read(reply, Page) == item
        return durations

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = pool.map(measure, [group.first, group.peer][:workers])
        times = [ns for batch in results for ns in batch]
    assert len(times) == workers * SAMPLES and p95(times) <= 1500 * MS
    return p95(times) // MS


def timed(group: Group, sample: Case, page: Page) -> tuple[int, int, int]:
    """使用真实已确认依据和两份实物。确定性重算、扫描与验字分别计时。"""
    with group.db.begin(group.peer_uid) as tx:
        ctx = match_state.load(tx, page.id, page.revision, None, lock=False)
        assert ctx.old
        start = monotonic_ns()
        result = matching.calculate(ctx, ctx.old.offer, ctx.old.materials)
        match = monotonic_ns() - start
        assert result.offer == ctx.old.offer
        data = review_state.load(tx, page.id, page.revision, lock=False).data
        start = monotonic_ns()
        issues = scan(data)
        rules = monotonic_ns() - start
        assert [(i.id, i.rule) for i in issues] == [(i.id, i.rule) for i in page.issues]
    state = stored(group, page)
    assert state.docx and state.pdf
    docx = payload(group, state.docx)
    pdf = payload(group, state.pdf)
    refs = tuple(o.ref for o in sample.base.originals)
    start = monotonic_ns()
    extracted = LocalRenderer().inspect(docx, pdf)
    actual = verify(
        replace(state, revision=state.revision - 1), sample.base.segments, refs, extracted, ()
    )
    proof = monotonic_ns() - start
    assert actual.proof and not actual.proof.failures
    assert max(match, rules, proof) <= BUDGET
    return match // MS, rules // MS, proof // MS
