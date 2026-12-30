"""离线核对本机客户端与受限服务的时间、归属及计量边界。
只使用合成帧和进程记录，不启动浏览器、监听或容器，不据此判定容量。
"""

import json
import os
import select
import subprocess
import sys
from collections.abc import Iterator
from typing import Literal, TextIO

import pytest

from apps.api.clients.documents import preview
from apps.api.services.preview import PreviewError, PreviewService
from scripts.dev.m0 import client_metrics, gateway, run
from scripts.dev.m0.client_metrics import ClientSampler, Reading
from scripts.dev.m0.host_client import Clock, conservative_window, summarize_client
from scripts.dev.m0.runtime import Browser, Job, Jobs, Missing
from tests import test_capacity as capacity
from tests import test_poc as marks
from tests.test_capacity import _services
from tests.test_sampling import ROLES, _frames

NS_PER_MS = 1_000_000


def _clock(host: int, local: int) -> tuple[int, int, int]:
    return ((host - 1) * NS_PER_MS, local * NS_PER_MS, (host + 1) * NS_PER_MS)


BROWSER_CLOCK: Clock = (_clock(1100, 1000), _clock(1400, 1300))
DOCUMENT_CLOCK: Clock = (_clock(1050, 550), _clock(1350, 850))


def test_two_members_get_only_their_own_watermarks(monkeypatch: pytest.MonkeyPatch) -> None:
    # 仅在进程内调用网关的会话装配和真实渲染，不需要静态资产或业务正文。
    monkeypatch.setattr(gateway, "DIST", None)
    pages = (((3, "A"),), ((11, "B"),), ((20, "C"),))
    monkeypatch.setattr(preview, "_paginate", lambda: pages)
    app, members = gateway._application("http://127.0.0.1:8143", 2)
    service: PreviewService = app.state.preview_service
    assert len(set(members)) == len(members) == 2
    for index, alias in ((0, "M0-A"), (1, "M0-B"), (0, "M0-A")):
        result = service.preview(
            session_id=members[index], project_id="project-01", anchor_id="anchor-01", revision=1
        )
        pixels = marks._region(marks.DECODE(result.png).samples, marks.WATERMARK)
        marks._check_mark(pixels, alias)
    with pytest.raises(PreviewError):
        service.authenticate(None)


def _jobs(scan: int = 700) -> Jobs:
    kinds: tuple[Literal["scan", "convert"], ...] = ("scan", "convert")
    items = [
        Job(
            id=str(index) * 64,
            kind=kind,
            queued=start - 1,
            started=start,
            progress=start + 1,
            finished=start + 20,
            failures=0,
            retries=0,
            deduplicated=False,
            resumed=False,
            status="completed",
        )
        for index, (kind, start) in enumerate(zip(kinds, (scan, 750), strict=True))
    ]
    return Jobs(submitted=[item.id for item in items], jobs=items)


def test_shared_services_count_once_without_client() -> None:
    assert run.ROLES == {"web": "p3-web", "api": "p3-web", "ocr": "p3-doc", "office": "p3-doc"}
    assert _services("app", run.ROLES) == {"p3-web", "p3-doc"}
    assert run.LIMITS == {"p3-web": 3 * 1024**3, "p3-doc": 4 * 1024**3}
    with pytest.raises(ValueError):
        _services("app", {**run.ROLES, "browser": "p3-web"})


def test_clock_alignment_preserves_raw_latency() -> None:
    browser = Browser(concurrency=1, interactions=[(1100, 1120), (1150, 1170)])
    assert conservative_window(1100, 1120, BROWSER_CLOCK) == (1202, 1219)
    assert conservative_window(700, 720, DOCUMENT_CLOCK) == (1202, 1219)
    packet = json.loads(run._combine(browser, _jobs(), 1, BROWSER_CLOCK, DOCUMENT_CLOCK))
    assert packet["interactionMs"] == [20, 20]
    assert capacity._p95(packet["interactionMs"]) == 20
    # 中点换算有 2 毫秒重叠，计入往返区间与截断误差后没有可证的交集。
    assert conservative_window(718, 738, DOCUMENT_CLOCK) == (1220, 1237)
    with pytest.raises(Missing):
        run._combine(browser, _jobs(718), 1, BROWSER_CLOCK, DOCUMENT_CLOCK)


@pytest.mark.parametrize("second", [(1103, 1117), (1120, 1130), (1118, 1130)])
def test_all_users_must_overlap_each_job(second: tuple[int, int]) -> None:
    browser = Browser(
        concurrency=2, interactions=[(1100, 1120), second, (1150, 1170), (1153, 1167)]
    )
    if second == (1103, 1117):
        result = json.loads(run._combine(browser, _jobs(), 2, BROWSER_CLOCK, DOCUMENT_CLOCK))
        assert result["concurrency"] == 2 and result["interactionMs"] == [20, 14, 20, 14]
    else:
        with pytest.raises(Missing):
            run._combine(browser, _jobs(), 2, BROWSER_CLOCK, DOCUMENT_CLOCK)


def test_clock_requires_order_and_coverage() -> None:
    before, after = BROWSER_CLOCK
    for clock in ((after, before), (before, before), DOCUMENT_CLOCK):
        with pytest.raises(Missing):
            conservative_window(1100, 1120, clock)


@pytest.fixture
def meter(monkeypatch: pytest.MonkeyPatch) -> Iterator[TextIO]:
    snapshots = iter(_frames())

    def collect(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        frame = next(snapshots)
        del frame["startNs"], frame["endNs"]
        return subprocess.CompletedProcess("offline", 0, json.dumps(frame).encode())

    monkeypatch.setenv("M0_CLIENT_SYNC", "1")
    monkeypatch.setattr(subprocess, "run", collect)
    source, target = os.pipe()
    with os.fdopen(source) as incoming, os.fdopen(target, "w", buffering=1) as outgoing:
        monkeypatch.setattr(sys, "stdin", incoming)
        yield outgoing


def test_one_ack_inside_each_service_window(
    meter: TextIO, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["meter", "--project", "m0-local", "--group", "app", "--users", "1"]
    monkeypatch.setattr(sys, "argv", [*argv, "--roles", json.dumps(ROLES)])
    jobs = _jobs()
    jobs.jobs[0].retries = jobs.jobs[0].failures = 1
    jobs.jobs[0].resumed = jobs.jobs[0].deduplicated = True
    packet = {**jobs.model_dump(), "concurrency": 1, "interactionMs": [20, 20]}
    # 连续写入使事件和确认共用一个管道缓冲区，交替读取不能吞掉下一条。
    meter.write('{"clientFrame":0}\n{"tick":true}\n{"clientFrame":1}\n')
    meter.write('{"tick":true}\n{"clientFrame":2}\n' + json.dumps(packet) + '\n{"clientFrame":3}\n')
    meter.close()
    assert capacity._measure() == 2
    first, baseline, *later, report = map(json.loads, capsys.readouterr().out.splitlines())
    assert [first, *later] == [{"clientFrame": i} for i in range(4)]
    assert baseline["baseline"]["startNs"] < baseline["baseline"]["endNs"]
    assert report["samples"] == 4 and report["p95Ms"] == 20
    assert report["groupPeakBytes"] == 600 and report["groupSamplesBytes"] == [50, 600, 550, 50]
    assert report["peaksBytes"]["machine"] == 1200 and "client" not in report


@pytest.mark.parametrize(
    "reply",
    [
        "",
        '{"clientFrame":0}',
        '{"clientFrame":1}\n',
        '{"clientFrame":false}\n',
        '{"clientFrame":0.0}\n',
        '{"clientFrame":"0"}\n',
        '{"clientFrame":0,"extra":1}\n',
        '{"clientFrame":1,"clientFrame":0}\n',
        '{"tick":true}\n',
        " " * 96 + '{"clientFrame":0}\n',
    ],
)
def test_invalid_confirmation_stops_sampling(
    meter: TextIO, reply: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(capacity, "MAX_PACKET", 96)
    meter.write(reply)
    meter.close()
    with pytest.raises(ValueError):
        capacity._sample("m0-local", {"doc", "web"}, 0)


def test_timeout_does_not_create_sample(meter: TextIO, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(select, "select", lambda *_: ([], [], []))
    with pytest.raises(ValueError):
        capacity._sample("m0-local", {"doc", "web"}, 0)


def test_failed_service_never_requests_client(
    meter: TextIO, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    meter.close()
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess("fail", 2)
    )
    with pytest.raises(ValueError):
        capacity._sample("m0-local", {"doc", "web"}, 0)
    assert capsys.readouterr().out == ""


class _Tree:
    """合成本轮驱动、浏览器及两个子进程。旁支没有读数，误采即失败。"""

    def __init__(self) -> None:
        self.edges: dict[int, tuple[int, ...]] = {10: (11, 99), 11: (12,), 12: (13, 14)}
        self.readings = {
            11: Reading(11, 52, 3 * NS_PER_MS),
            12: Reading(12, 25, 4 * NS_PER_MS),
            13: Reading(13, 35, 6 * NS_PER_MS),
            14: Reading(14, 10, 5 * NS_PER_MS),
        }

    def children(self, pid: int) -> tuple[int, ...]:
        return self.edges.get(pid, ())

    def read(self, pid: int) -> Reading:
        return self.readings[pid]


def test_only_this_drivers_descendants_are_browser_costs(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = _Tree()
    sampler = ClientSampler(reader, 10)
    monkeypatch.setattr(client_metrics, "_for_driver", lambda *_: sampler)
    monkeypatch.delenv("M0_CLIENT_SYNC", raising=False)
    with pytest.raises(RuntimeError):
        client_metrics.sample_client(11)
    monkeypatch.setenv("M0_CLIENT_SYNC", "1")
    assert client_metrics.sample_client(11) == {
        "browserProcesses": 3,
        "browserRssBytes": 70,
        "browserCpuMs": 15,
        "driverRssBytes": 52,
        "driverCpuMs": 3,
    }
    reader.edges[12] = (13,)
    reader.readings[12] = Reading(12, 25, 7 * NS_PER_MS)
    after = client_metrics.sample_client(11)
    assert (after["browserRssBytes"], after["browserCpuMs"]) == (60, 18)
    assert client_metrics.sample_client(11) == after


@pytest.mark.parametrize("parent, children", [((), (12,)), ((11,), ()), ((11,), (12, 12))])
def test_unattributed_browser_is_rejected(
    parent: tuple[int, ...], children: tuple[int, ...]
) -> None:
    reader = _Tree()
    reader.edges.update({10: parent, 11: children})
    with pytest.raises(RuntimeError):
        ClientSampler(reader, 10).sample(11)


def _client_frames() -> list[dict[str, int]]:
    return [
        {
            "browserProcesses": 2,
            "browserRssBytes": browser,
            "driverRssBytes": driver,
            "browserCpuMs": browser_cpu,
            "driverCpuMs": driver_cpu,
        }
        for browser, driver, browser_cpu, driver_cpu in [
            (100, 45, 500, 60),
            (910, 41, 510, 63),
            (220, 81, 530, 66),
            (115, 49, 565, 72),
        ]
    ]


def test_client_peak_and_cpu_delta_are_separate_from_service_peaks() -> None:
    assert summarize_client(_client_frames()) == {
        "samples": 4,
        "browserPeakRssBytes": 910,
        "driverPeakRssBytes": 81,
        "browserCpuMs": 65,
        "driverCpuMs": 12,
    }


@pytest.mark.parametrize(
    "field, value",
    [
        ("browserProcesses", 0),
        ("browserRssBytes", -1),
        ("driverRssBytes", True),
        ("browserCpuMs", 499),
        ("driverCpuMs", 59),
    ],
)
def test_incomplete_or_reversed_client_data_is_rejected(field: str, value: int) -> None:
    frames = _client_frames()
    frames[1][field] = value
    with pytest.raises(RuntimeError):
        summarize_client(frames)
    del frames[1][field]
    with pytest.raises(RuntimeError):
        summarize_client(frames)


def test_no_client_load_frame_is_not_a_measurement() -> None:
    with pytest.raises(RuntimeError):
        summarize_client(_client_frames()[::3])
