"""用离线帧复现容器峰值和后台负载遗漏。
只验证测量口径与采集错误处理，不提供真实容量结论。
"""

import json
import subprocess
import sys
from io import StringIO

import pytest

from scripts.dev.m0 import sampling
from scripts.dev.m0.runtime import guarded
from tests import test_capacity as capacity
from tests.test_capacity import _services, _summarize_samples

ROLES = {"web": "web", "api": "web", "ocr": "doc", "office": "doc"}
SERVICES = _services("app", ROLES)


def _frames() -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for index, (doc, web, background) in enumerate(
        [(20, 30, 0), (500, 100, 1), (100, 450, 0), (20, 30, 0)]
    ):
        result.append(
            {
                "cpu": 4,
                "memory": 8000,
                "machine": 1200,
                "otherRunning": background,
                "startNs": 10 * index,
                "endNs": 10 * index + 1,
                "services": {
                    name: {
                        "current": value,
                        "cgroupPeakSinceStart": peak,
                        "oom": 0,
                        "oomKill": 0,
                        "cpuMilli": 2000,
                        "limit": 2000,
                        "dockerStats": f"{value}B / 2KiB",
                        "instance": ("a" if name == "doc" else "b") * 64,
                    }
                    for name, value, peak in (("doc", doc, 650), ("web", web, 480))
                },
            }
        )
    return result


def test_only_sum_simultaneous_usage_of_distinct_containers() -> None:
    result = _summarize_samples(_frames(), SERVICES)
    assert result["peaksBytes"] == {"machine": 1200, "doc": 500, "web": 450}
    assert result["groupPeakBytes"] == 600
    assert result["groupSamplesBytes"] == [50, 600, 550, 50]
    assert result["otherRunningSamples"] == [0, 1, 0, 0]
    assert result["cgroupPeakSinceStartBytes"] == {"doc": 650, "web": 480}


@pytest.mark.parametrize("field", ["otherRunning", "endNs", "machine"])
def test_missing_frame_evidence_stops_the_report(field: str) -> None:
    frames = _frames()
    del frames[1][field]
    with pytest.raises((KeyError, ValueError)):
        _summarize_samples(frames, SERVICES)


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        ("current", True),
        ("limit", 0),
        ("instance", "b" * 64),
        ("instance", "c" * 64),
        ("cgroupPeakSinceStart", 490),
        ("cgroupPeakSinceStart", 700),
        ("dockerStats", "NaN"),
    ],
)
def test_inconsistent_middle_frame_is_unverified(key: str, invalid: object) -> None:
    frames = _frames()
    rows = frames[1]["services"]
    assert isinstance(rows, dict)
    rows["doc"][key] = invalid
    with pytest.raises(ValueError):
        _summarize_samples(frames, SERVICES)


def test_oom_kill_is_a_failure() -> None:
    frames = _frames()
    rows = frames[1]["services"]
    assert isinstance(rows, dict)
    rows["doc"]["oomKill"] = 1
    with pytest.raises(AssertionError, match="OOM"):
        _summarize_samples(frames, SERVICES)


DOC, WEB, OTHER = "a" * 64, "b" * 64, "c" * 64
PROJECT = "m0-local"
MEMORY = ["MemTotal: 8192 kB", "MemAvailable: 4096 kB"]
COUNTERS = ["500", "650", "2048", "200000 100000", "oom 0", "oom_kill 0", *MEMORY]


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, list[str]], list[tuple[str, ...]]]:
    replies = {
        "ps": [f"{DOC}\tdoc", f"{WEB}\tweb", f"{OTHER}\tunrelated"],
        "info": ["4 8388608 3"],
        "stats": [f"{WEB}\t30B / 2KiB", f"{DOC}\t500B / 2KiB"],
        "exec": COUNTERS.copy(),
    }
    calls: list[tuple[str, ...]] = []

    def offline(*args: str) -> list[str]:
        calls.append(args)
        return replies[args[0]]

    monkeypatch.setattr(sampling, "_docker", offline)
    return replies, calls


def test_single_batch_resolves_only_the_requested_project(
    docker: tuple[dict[str, list[str]], list[tuple[str, ...]]],
) -> None:
    _, calls = docker
    snapshot = sampling.collect(PROJECT, SERVICES)
    assert snapshot["otherRunning"] == 1
    assert snapshot["machine"] == 4096 * 1024
    rows = snapshot["services"]
    assert isinstance(rows, dict) and set(rows) == {"web", "doc"}
    assert rows["web"]["dockerStats"] == "30B / 2KiB"
    assert rows["doc"]["cgroupPeakSinceStart"] == 650
    (listing,) = [args for args in calls if args[0] == "ps"]
    assert f"label=com.docker.compose.project={PROJECT}" in listing
    (stats,) = [args for args in calls if args[0] == "stats"]
    assert stats[-2:] == (DOC, WEB)
    assert sorted(args[1] for args in calls if args[0] == "exec") == [DOC, WEB]
    assert not any(OTHER in args for args in calls)


@pytest.mark.parametrize(
    ("command", "response"),
    [
        ("stats", []),
        ("stats", [f"{DOC}\t500B / 2KiB"] * 2),
        ("stats", [f"{DOC}\t500B / 2KiB", f"{WEB}\t0B / 0B"]),
        ("stats", [f"{DOC}\t500B / 2KiB", f"{OTHER}\t30B / 2KiB"]),
        ("ps", [f"{DOC}\tdoc", f"{DOC}\tweb"]),
        ("ps", [f"{DOC}\tdoc", f"{WEB}\tweb", f"{OTHER}\tdoc"]),
        ("ps", []),
        ("exec", [*COUNTERS[:3], "max 100000", *COUNTERS[4:]]),
        ("exec", [*COUNTERS[:3], "200000 0", *COUNTERS[4:]]),
        ("exec", [*COUNTERS[:5], *MEMORY]),
        ("exec", COUNTERS[:-1]),
        ("info", ["4 8388608 1"]),
    ],
)
def test_failed_collection_cannot_create_a_frame(
    docker: tuple[dict[str, list[str]], list[tuple[str, ...]]],
    command: str,
    response: list[str],
) -> None:
    replies, _ = docker
    replies[command] = response
    with pytest.raises(ValueError):
        sampling.collect(PROJECT, SERVICES)


@pytest.mark.parametrize("problem", ["timeout", "exit"])
def test_cli_failure_stays_unverified_without_a_partial_frame(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], problem: str
) -> None:
    calls = []

    def fail(cmd: list[str], *, timeout: int, check: bool, **kwargs: object) -> None:
        calls.append((cmd, timeout, check))
        if problem == "timeout":
            raise subprocess.TimeoutExpired(cmd, timeout)
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", fail)
    monkeypatch.setattr(sys, "argv", ["sampling", PROJECT, "web", "doc"])
    monkeypatch.setenv("M0_EXCLUSIVE", "P3")
    monkeypatch.setenv("M0_PREVIOUS", "P2")
    assert guarded(sampling.main) == 2
    ((cmd, timeout, check),) = calls
    assert cmd[:3] == list(sampling.DOCKER) and 0 < timeout < 60 and check
    output = capsys.readouterr()
    assert output.out == "" and "未验证" in output.err


def test_offline_report_preserves_ticks_and_local_only_result(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    frames = iter(_frames())

    def sample(project: str, services: set[str]) -> dict[str, object]:
        assert project == PROJECT and services == SERVICES
        return next(frames)

    job = {
        "queued": 1,
        "started": 2,
        "progress": 3,
        "finished": 4,
        "status": "completed",
        "retries": 1,
        "failures": 1,
        "deduplicated": True,
        "resumed": True,
    }
    result = {
        "concurrency": 1,
        "interactionMs": [10, 15],
        "submitted": ["scan", "convert"],
        "jobs": [{**job, "id": kind, "kind": kind} for kind in ("scan", "convert")],
    }
    args = ["meter", "--project", PROJECT, "--roles", json.dumps(ROLES), "--group", "app"]
    monkeypatch.setattr(sys, "argv", [*args, "--users", "1"])
    monkeypatch.setattr(sys, "stdin", StringIO('{"tick":true}\n' * 2 + json.dumps(result) + "\n"))
    monkeypatch.setattr(capacity, "_sample", sample)
    assert capacity._measure() == 2
    baseline, report = map(json.loads, capsys.readouterr().out.splitlines())
    assert baseline["baseline"]["otherRunning"] == 0
    assert report["machine"] == "本地分档，目标未验证"
    assert report["groupPeakBytes"] == 600 and report["samples"] == 4
    assert report["otherRunningSamples"] == [0, 1, 0, 0]
    assert report["p95Ms"] == 15 and report["end"]["otherRunning"] == 0


@pytest.mark.parametrize("fault", ["overlap", "backwards", "no-stats", "no-oom"])
def test_incomplete_or_out_of_order_batch_is_not_a_measurement(fault: str) -> None:
    frames = _frames()
    rows = frames[1]["services"]
    assert isinstance(rows, dict)
    if fault == "overlap":
        frames[1]["startNs"] = 0
    elif fault == "backwards":
        frames[1]["endNs"] = 5
    elif fault == "no-stats":
        del rows["doc"]["dockerStats"]
    else:
        del rows["web"]["oomKill"]
    with pytest.raises(ValueError):
        _summarize_samples(frames, SERVICES)
