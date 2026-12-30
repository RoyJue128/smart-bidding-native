"""核对 P3 同一时间窗的限额、进程峰值和任务事件，输出脱敏的分组结果。
纯函数回归只证明统计口径，实际容量必须使用独占环境的采样。
"""

import argparse
import json
import os
import re
import select
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from time import monotonic, monotonic_ns

import pytest

from scripts.dev.m0.runtime import MAX_PACKET
from scripts.dev.m0.sampling import Snapshot, summarize_windows

GIB = 1024**3
P95_LIMIT_MS = 1500
TIMEOUT = 60
APP = frozenset({"web", "api", "ocr", "office"})
FULL = APP | {"auth", "db", "storage", "embedding"}
GROUPS = {"app": APP, "full": FULL}
ROUNDS = (("app", 1), ("app", 2), ("full", 1), ("full", 2))
type Limits = tuple[int, int]


def _count(value: object, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError("缺少有效的整型测量值")
    return value


def _p95(samples: Sequence[object]) -> int:
    if not samples:
        raise ValueError("无交互耗时样本")
    rank = (95 * len(samples) + 99) // 100
    return sorted(_count(item) for item in samples)[rank - 1]


def _limits(cpu: int, memory: int, target: Limits | None) -> str:
    measured = (_count(cpu, 1), _count(memory, 1))
    if target is None:
        return "本地分档，目标未验证"
    if measured != target:
        return "限额不匹配，目标未验证"
    return "与目标限额一致"


def _check_delivery(submitted: list[str], completed: list[str]) -> None:
    assert submitted and len(set(submitted)) == len(submitted), "提交代号缺失或重复"
    assert Counter(submitted) == Counter(completed), "任务丢失或重复"


def _peaks(readings: Sequence[dict[str, int]], services: Iterable[str]) -> dict[str, int]:
    required = {"machine", *services}
    if not readings or any(set(row) != required for row in readings):
        raise ValueError("缺少同窗整机或服务内存读数")
    return {key: max(_count(row[key], 1) for row in readings) for key in sorted(required)}


def _services(group: str, roles: dict[str, str]) -> set[str]:
    if set(roles) != GROUPS[group]:
        raise ValueError("缺少角色映射，或应用组混入额外服务")
    if not all(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", name) for name in roles.values()):
        raise ValueError("服务代号不合规")
    if "machine" in roles.values():
        raise ValueError("服务名与整机读数冲突")
    return set(roles.values())


def _job(event: dict[str, object]) -> tuple[int, int, int, int, int]:
    queued, started, progress, finished = (
        _count(event.get(key)) for key in ("queued", "started", "progress", "finished")
    )
    if not queued <= started <= progress <= finished:
        raise ValueError("任务时间戳乱序")
    retries = _count(event.get("retries"))
    failures = _count(event.get("failures"))
    if retries and event.get("resumed") is not True:
        raise ValueError("缺少检查点恢复记录")
    return started - queued, progress - queued, finished - queued, failures, retries


def _summarize_jobs(record: dict[str, object]) -> list[dict[str, object]]:
    submitted = record["submitted"]
    events = record["jobs"]
    if not isinstance(submitted, list) or not isinstance(events, list):
        raise ValueError("缺少任务清单")
    _check_delivery(submitted, [event["id"] for event in events])
    if {event["kind"] for event in events} != {"scan", "convert"}:
        raise ValueError("缺少扫描或转换实测")
    if not any(event["deduplicated"] is True for event in events):
        raise ValueError("缺少重复提交核验")
    if not any(event["resumed"] is True and event["retries"] > 0 for event in events):
        raise ValueError("缺少重试恢复实测")
    assert all(event["status"] == "completed" for event in events), "存在未完成任务"
    if any(
        type(event["deduplicated"]) is not bool or type(event["resumed"]) is not bool
        for event in events
    ):
        raise ValueError("无有效去重结果")
    keys = ("waitMs", "firstProgressMs", "totalMs", "failures", "retries")
    return [
        {
            "kind": event["kind"],
            **dict(zip(keys, _job(event), strict=True)),
            "resumed": event["resumed"] is True,
            "deduplicated": event["deduplicated"] is True,
        }
        for event in events
    ]


def _read_line() -> str:
    # 事件与确认共用管道，不能让文本缓冲区预读下一帧后再等待描述符。
    fd = sys.stdin.fileno()
    deadline = monotonic() + TIMEOUT
    line = bytearray()
    while len(line) < MAX_PACKET:
        remaining = deadline - monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise ValueError("采样同步超时")
        if not (byte := os.read(fd, 1)):
            raise ValueError("采样管道中断")
        if byte == b"\n":
            return line.decode()
        line.extend(byte)
    raise ValueError("采样包超长")


def _sample(project: str, services: set[str], frame: int | None = None) -> dict[str, object]:
    start = monotonic_ns()
    result = subprocess.run(
        ["scripts/dev/measure.sh", "_sample", project, *sorted(services)],
        capture_output=True,
        timeout=TIMEOUT,
        check=False,
    )
    if result.returncode:
        raise ValueError("未取得同窗服务或 cgroup v2 读数")
    value = Snapshot.model_validate_json(result.stdout).model_dump(by_alias=True)
    if frame is not None:
        print(f'{{"clientFrame":{frame}}}', flush=True)
        reply = _read_line().strip(" \t")
        if not re.fullmatch(rf'{{[ \t]*"clientFrame"[ \t]*:[ \t]*{frame}[ \t]*}}', reply):
            raise ValueError("客户端采样确认不符")
    value.update(startNs=start, endNs=monotonic_ns())
    return value


def _summarize_samples(samples: list[dict[str, object]], services: set[str]) -> dict[str, object]:
    if len(samples) < 3:
        raise ValueError("需基线、负载中、完成后三个时间点")
    windows: list[dict[str, int]] = []
    limits: dict[str, tuple[int, int]] = {}
    for sample in samples:
        if (sample["cpu"], sample["memory"]) != (samples[0]["cpu"], samples[0]["memory"]):
            raise ValueError("机器资源上限发生变化")
        readings = sample["services"]
        if not isinstance(readings, dict) or set(readings) != services:
            raise ValueError("服务集不完整")
        snapshot = {"machine": _count(sample["machine"], 1)}
        for name, service in readings.items():
            assert _count(service["oom"]) == 0, "cgroup 记录到 OOM"
            snapshot[name] = _count(service["current"], 1)
            limit = (_count(service["cpuMilli"], 1), _count(service["limit"], 1))
            assert limits.setdefault(name, limit) == limit, "本轮限额发生变化"
        windows.append(snapshot)
    return {
        "peaksBytes": _peaks(windows, services),
        "limits": limits,
        "samples": len(samples),
        **summarize_windows(samples),
    }


def _measure() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--roles", required=True, help="角色到服务名的 JSON 对象")
    parser.add_argument("--group", choices=GROUPS, required=True)
    parser.add_argument("--users", type=int, choices=(1, 2), required=True)
    parser.add_argument("--target", type=int, nargs=2, metavar=("CPU", "BYTES"))
    args = parser.parse_args()
    services = _services(args.group, json.loads(args.roles))
    sync = os.getenv("M0_CLIENT_SYNC") == "1"
    source = (args.project, services)
    samples = [_sample(*source, 0) if sync else _sample(*source)]
    print(json.dumps({"baseline": samples[0]}, ensure_ascii=False), flush=True)
    # 每个 tick 对应负载驱动的实际操作边界，末包给出本轮时序和结果，缺失即停止。
    for raw in iter(_read_line, "") if sync else sys.stdin:
        event = json.loads(raw)
        if sync and ("clientFrame" in event or ("tick" in event and event["tick"] is not True)):
            raise ValueError("采样消息乱序")
        samples.append(_sample(*source, len(samples)) if sync else _sample(*source))
        if event == {"tick": True}:
            continue
        metrics = _summarize_samples(samples, services)
        jobs = _summarize_jobs(event)
        if not isinstance(event["interactionMs"], list):
            raise ValueError("无法计算 P95")
        p95 = _p95(event["interactionMs"])
        assert _count(event["concurrency"]) == args.users, "实际并发不符"
        target = (args.target[0], args.target[1]) if args.target else None
        match = _limits(_count(samples[0]["cpu"]), _count(samples[0]["memory"]), target)
        result = {
            "group": args.group,
            "users": args.users,
            "machine": match,
            "end": samples[-1],
            "jobs": jobs,
            "order": ROUNDS,
            "p95Ms": p95,
            "interactions": len(event["interactionMs"]),
            **metrics,
        }
        print(json.dumps(result, ensure_ascii=False))
        assert p95 <= P95_LIMIT_MS, "常规交互 P95 超限"
        return 0 if match == "与目标限额一致" else 2
    raise ValueError("未收到任务结果")


def test_p95_uses_nearest_rank_and_inclusive_limit() -> None:
    assert _p95([1501, 1500] + [1] * 18) == 1500
    assert _p95([1501, 1501] + [1] * 18) == 1501
    assert _p95([1500]) == 1500


@pytest.mark.parametrize("samples", [[], [-1], [True], [1.5], ["100"]])
def test_invalid_timing_is_not_a_zero(samples: list[object]) -> None:
    with pytest.raises(ValueError):
        _p95(samples)


def test_local_tiers_do_not_certify_target() -> None:
    assert _limits(4, 8 * GIB, None) == "本地分档，目标未验证"
    assert _limits(8, 16 * GIB, None) == "本地分档，目标未验证"
    assert _limits(15, 16_747_134_976, (8, 16 * GIB)) == "限额不匹配，目标未验证"


@pytest.mark.parametrize("results", [[], ["scan"], ["scan", "scan", "convert"]])
def test_queue_detects_missing_or_duplicate_results(results: list[str]) -> None:
    with pytest.raises(AssertionError, match="丢失或重复"):
        _check_delivery(["scan", "convert"], results)


def test_peak_uses_entire_machine_at_same_instant() -> None:
    readings = [
        {"machine": 650, "api": 100, "ocr": 500},
        {"machine": 600, "api": 500, "ocr": 50},
    ]
    assert _peaks(readings, {"api", "ocr"}) == {"machine": 650, "api": 500, "ocr": 500}


def test_incomplete_group_cannot_report_a_peak() -> None:
    with pytest.raises(ValueError):
        _peaks([{"machine": 650, "ocr": 500}], {"api", "ocr"})


def test_group_mapping_allows_shared_process_only_once() -> None:
    mapping = {"web": "gateway", "api": "gateway", "ocr": "scan", "office": "office"}
    assert _services("app", mapping) == {"gateway", "scan", "office"}
    with pytest.raises(ValueError):
        _services("full", mapping)


def test_incomplete_checkpoint_cannot_count_as_recovery() -> None:
    with pytest.raises(ValueError):
        _job({"queued": 0, "started": 1, "progress": 2, "finished": 3, "retries": 1})


def test_record_timing_and_recovered_scan() -> None:
    timings = _job(
        {
            "kind": "scan",
            "queued": 5,
            "started": 20,
            "progress": 50,
            "finished": 100,
            "failures": 1,
            "retries": 1,
            "resumed": True,
            "deduplicated": True,
        }
    )
    assert timings == (15, 45, 95, 1, 1)


if __name__ == "__main__":
    try:
        sys.exit(_measure())
    except AssertionError:
        sys.exit("P3 失败，限额、交互或任务结果不符合约定")
    except (KeyError, TypeError, ValueError, OSError, AttributeError, subprocess.TimeoutExpired):
        print("P3 未验证，缺少完整的运行时采样或任务事件", file=sys.stderr)
        sys.exit(2)
