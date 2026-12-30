"""一次只为指定本机 Compose 项目采集一帧，按同一帧的容器用量汇总。
不启动容器、不触碰其他项目，不以容器生命周期峰值推算整组峰值。
"""

import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from pydantic import Field, NonNegativeInt, PositiveInt

from scripts.dev.m0.runtime import Record, guarded

DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
TIMEOUT_SECONDS = 10
MAX_SERVICES = 8
ID = re.compile(r"[0-9a-f]{64}")
SERVICE = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
PROJECT = re.compile(r"m0-[a-z0-9][a-z0-9_-]{0,55}")
SIZE = r"[0-9]+(?:\.[0-9]+)?(?:[KMGTPE]i?)?B"
USAGE = rf"^{SIZE} / {SIZE}$"
CGROUP = "/sys/fs/cgroup/"
FILES = ("memory.current", "memory.peak", "memory.max", "cpu.max", "memory.events")


class Reading(Record):
    instance: str = Field(pattern=r"^[0-9a-f]{64}$")
    current: PositiveInt
    limit: PositiveInt
    cpu_milli: PositiveInt = Field(alias="cpuMilli")
    peak: PositiveInt = Field(alias="cgroupPeakSinceStart")
    oom: NonNegativeInt
    oom_kill: NonNegativeInt = Field(alias="oomKill")
    stats: str = Field(alias="dockerStats", pattern=USAGE)


class Snapshot(Record):
    cpu: PositiveInt
    memory: PositiveInt
    machine: PositiveInt
    other_running: NonNegativeInt = Field(alias="otherRunning")
    services: dict[str, Reading]


class Window(Snapshot):
    start: NonNegativeInt = Field(alias="startNs")
    end: PositiveInt = Field(alias="endNs")


def _check_identity(frame: Window, prior: Window | None) -> None:
    if frame.end <= frame.start or (prior is not None and frame.start < prior.end):
        raise ValueError("采样窗口无效")
    instances = {row.instance for row in frame.services.values()}
    if (
        not instances
        or len(instances) != len(frame.services)
        or (prior is not None and frame.services.keys() != prior.services.keys())
    ):
        raise ValueError("重复或缺失容器")
    for name, row in frame.services.items():
        previous = prior.services[name] if prior is not None else row
        if row.instance != previous.instance or row.peak < previous.peak:
            raise ValueError("测量期间容器或计数器重置")
        if row.peak < row.current:
            raise ValueError("内存读数不一致")
        if row.oom or row.oom_kill:
            raise AssertionError("cgroup 记录到 OOM 或 OOM kill")


def summarize_windows(samples: list[dict[str, object]]) -> dict[str, object]:
    """按时间顺序汇总基线、负载和结束帧。缺测抛 ValueError，OOM 抛 AssertionError。"""
    if len(samples) < 3:
        raise ValueError("缺少测量窗口")
    frames = [Window.model_validate(sample) for sample in samples]
    totals = []
    prior: Window | None = None
    for frame in frames:
        _check_identity(frame, prior)
        totals.append(sum(row.current for row in frame.services.values()))
        prior = frame
    return {
        "groupPeakBytes": max(totals),
        "groupSamplesBytes": totals,
        "otherRunningSamples": [frame.other_running for frame in frames],
        "cgroupPeakSinceStartBytes": {name: row.peak for name, row in frames[-1].services.items()},
    }


def _docker(*args: str) -> list[str]:
    result = subprocess.run(
        [*DOCKER, *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=TIMEOUT_SECONDS,
        text=True,
        encoding="ascii",
    )
    return result.stdout.splitlines()


def _containers(project: str, services: set[str]) -> dict[str, str]:
    if not PROJECT.fullmatch(project) or not 0 < len(services) <= MAX_SERVICES:
        raise ValueError("项目或服务数量无效")
    if not all(SERVICE.fullmatch(name) and name != "machine" for name in services):
        raise ValueError("服务代号无效")
    rows = _docker(
        "ps",
        "--no-trunc",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--format",
        '{{.ID}}\t{{.Label "com.docker.compose.service"}}',
    )
    selected: dict[str, str] = {}
    for line in rows:
        identifier, name = line.split(maxsplit=1)
        if name not in services:
            continue
        if not ID.fullmatch(identifier) or name in selected or identifier in selected.values():
            raise ValueError("容器身份不明确")
        selected[name] = identifier
    if selected.keys() != services:
        raise ValueError("项目服务缺失")
    return selected


def _stats(identifiers: set[str]) -> dict[str, str]:
    rows = _docker(
        "stats",
        "--no-stream",
        "--no-trunc",
        "--format",
        "{{.ID}}\t{{.MemUsage}}",
        *sorted(identifiers),
    )
    readings = {}
    for line in rows:
        identifier, usage = line.split(maxsplit=1)
        if (
            identifier in readings
            or identifier not in identifiers
            or not re.fullmatch(USAGE, usage)
        ):
            raise ValueError("容器统计异常")
        if not re.search(r"[1-9]", usage.split(" / ")[1]):
            raise ValueError("容器统计无有效内存限额")
        readings[identifier] = usage
    if readings.keys() != identifiers:
        raise ValueError("缺少容器统计")
    return readings


def _number(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError("缺少有限的无符号读数")
    return int(value)


def _metric(lines: list[str], key: str, unit: str = "") -> int:
    matches = [parts for parts in map(str.split, lines) if parts[:1] == [key]]
    (parts,) = matches
    if len(parts) < 2 or parts[2:] != unit.split():
        raise ValueError("内存读数单位无效")
    return _number(parts[1])


def _cgroup(identifier: str) -> tuple[dict[str, object], int]:
    rows = _docker("exec", identifier, "cat", *(CGROUP + f for f in FILES), "/proc/meminfo")
    current, peak, limit, cpu, *events = rows
    quota, period = map(_number, cpu.split())
    total = _metric(events, "MemTotal:", "kB")
    free = _metric(events, "MemAvailable:", "kB")
    if not period or not 0 < _number(current) <= _number(peak) or not 0 <= free < total:
        raise ValueError("资源限额或读数异常")
    return {
        "instance": sha256(identifier.encode()).hexdigest(),
        "current": _number(current),
        "cgroupPeakSinceStart": _number(peak),
        "limit": _number(limit),
        "cpuMilli": 1000 * quota // period,
        "oom": _metric(events, "oom"),
        "oomKill": _metric(events, "oom_kill"),
    }, (total - free) * 1024


def collect(project: str, services: set[str]) -> dict[str, object]:
    """按项目和去重的服务采集一帧。缺测抛 ValueError，命令失败抛 SubprocessError。"""
    selected = _containers(project, services)
    # stats 只调用一次；并发读取同一批 cgroup，避免逐个等待 stats 造成采样错位。
    with ThreadPoolExecutor(max_workers=len(selected) + 2) as pool:
        stats = pool.submit(_stats, set(selected.values()))
        info = pool.submit(
            _docker, "info", "--format", "{{.NCPU}} {{.MemTotal}} {{.ContainersRunning}}"
        )
        groups = {name: pool.submit(_cgroup, ident) for name, ident in selected.items()}
    (resources,) = info.result()
    cpu, memory, running = map(_number, resources.split())
    usage = stats.result()
    machine = 0
    rows = {}
    for name, future in groups.items():
        reading, used = future.result()
        machine = max(machine, used)
        rows[name] = {**reading, "dockerStats": usage[selected[name]]}
    frame = Snapshot.model_validate(
        {
            "cpu": cpu,
            "memory": memory,
            "otherRunning": running - len(selected),
            "machine": machine,
            "services": rows,
        }
    )
    return frame.model_dump(by_alias=True)


def main() -> int:
    """将本轮服务读数写入标准输出，成功返回 0，缺测由独占入口转换为 2。"""
    project, *services = sys.argv[1:]
    print(json.dumps(collect(project, set(services))))
    return 0


if __name__ == "__main__":
    sys.exit(guarded(main))
