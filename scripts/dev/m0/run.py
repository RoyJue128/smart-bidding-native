# 仅在授权后驱动本轮两个离线容器，将真实交互与作业事件交给既有采样器。
# 不安装或构建镜像，不提供目标机参数，不启动完整组，不自动切换里程碑。
import argparse
import base64
import json
import os
import re
import signal
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns

from scripts.dev.m0.gateway import loopback
from scripts.dev.m0.host_client import (
    NS,
    Client,
    Clock,
    Point,
    conservative_window,
    control_window,
    driver_process,
    handshake,
    receive,
    send,
)
from scripts.dev.m0.ocr import FIELDS
from scripts.dev.m0.runtime import (
    HASH,
    MAX_PACKET,
    PULSE_SECONDS,
    SAMPLE,
    SAMPLE_HASH,
    Browser,
    Job,
    Jobs,
    Process,
    Score,
    digest,
    document_events,
    emit,
    guarded,
    owned_process,
    require,
    verified_report,
)

ROLES = {"web": "p3-web", "api": "p3-web", "ocr": "p3-doc", "office": "p3-doc"}
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
PROJECT = re.compile("m0-p3-[a-z0-9][a-z0-9-]{0,44}")
DEADLINE_SECONDS = 540
LIMITS = {"p3-web": 3 * 1024**3, "p3-doc": 4 * 1024**3}
NS_PER_SECOND = 1_000_000_000
MAX_SILENCE_NS = 2 * PULSE_SECONDS * NS_PER_SECOND


def _environment(temp: Path) -> dict[str, str]:
    plugins = temp / "cli-plugins"
    plugins.mkdir()
    binary = Path("/Applications/Docker.app/Contents/Resources/cli-plugins/docker-compose")
    if binary.is_file():
        (plugins / "docker-compose").symlink_to(binary)
    return {
        "PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin",
        "HOME": str(temp),
        "DOCKER_CONFIG": str(temp),
        "M0_EXCLUSIVE": os.environ["M0_EXCLUSIVE"],
        "M0_PREVIOUS": os.environ["M0_PREVIOUS"],
        "M0_REPORT_SHA256": os.environ["M0_REPORT_SHA256"],
    }


def _compose(project: str) -> list[str]:
    scope = [*DOCKER, "compose", "--project-name", project, "--env-file", "/dev/null"]
    config = ["-f", "compose.yaml", "--profile", "p3-app"]
    return [*scope, *config, "run", "--rm", "--no-deps", "--pull", "never", "-T"]


def _overlap(job: Job, windows: list[tuple[int, int]], clock: Clock) -> None:
    require(
        0 <= job.queued <= job.started <= job.progress <= job.finished
        and job.started < job.finished,
        "任务时序不完整",
    )
    begin, finish = conservative_window(job.started, job.finished, clock)
    require(
        any(start < finish and end > begin for start, end in windows),
        "未观察到全部用户交互与文档任务重叠",
    )


def _combine(
    browser: Browser, jobs: Jobs, users: int, browser_clock: Clock, document_clock: Clock
) -> bytes:
    require(type(users) is int and users in (1, 2), "测量人数无效")
    require(browser.concurrency == users and len(browser.interactions) >= 2 * users, "交互并发不足")
    # 同轮所有用户都在交互的交集才算并发，同一批结束后才能开始下一批。
    windows = []
    last_end = 0
    for index in range(0, len(browser.interactions), users):
        batch = browser.interactions[index : index + users]
        starts, ends = zip(*batch, strict=True)
        require(
            len(batch) == users and min(starts) >= last_end and max(starts) < min(ends),
            "并发时窗无效",
        )
        windows.append(conservative_window(max(starts), min(ends), browser_clock))
        require(
            min(starts) >= browser_clock[0][1] // NS and max(ends) <= browser_clock[1][1] // NS,
            "交互超出校时范围",
        )
        last_end = max(ends)
    require([job.kind for job in jobs.jobs] == ["scan", "convert"], "缺真实文档任务")
    require(
        len(set(jobs.submitted)) == 2 and jobs.submitted == [job.id for job in jobs.jobs],
        "任务清单不符",
    )
    require(jobs.jobs[0].finished <= jobs.jobs[1].started, "文档处理并发超限")
    for job in jobs.jobs:
        _overlap(job, windows, document_clock)
    return json.dumps(
        {
            **jobs.model_dump(),
            "concurrency": browser.concurrency,
            "interactionMs": [end - start for start, end in browser.interactions],
        }
    ).encode()


def _baseline(meter: Process) -> int:
    sample = json.loads(receive(meter))["baseline"]
    require(sample["otherRunning"] == 0, "独占环境仍有其他容器")
    require(set(sample["services"]) == set(ROLES.values()), "服务未正确去重")
    for name, limit in LIMITS.items():
        entry = sample["services"][name]
        require(entry["cpuMilli"] == 2000 and entry["limit"] == limit, "服务配额不符")
    start, end = sample["startNs"], sample["endNs"]
    require(type(start) is int and type(end) is int and 0 <= start < end, "基线采样时长缺失")
    duration: int = end - start
    emit({"baseline": sample})
    return duration


def _observe(client: Client, doc: Process, interval: int) -> tuple[Jobs, int]:
    # 采样器串行消费，按本轮基线耗时合并过密请求。只转发收到的实时事件，不补历史点。
    driver, meter = client.driver, client.meter
    events = document_events(doc, driver, meter)
    previous = monotonic_ns()
    sent = 0
    next_sample = previous
    while True:
        message = next(events)
        now = monotonic_ns()
        require(driver.poll() is None and meter.poll() is None, "服务或采样器提前退出")
        require(now - previous <= MAX_SILENCE_NS, "实测进度中断")
        event = json.loads(message)
        if not isinstance(event, dict) or set(event) != {"tick"}:
            require(sent > 0, "缺少实测进度")
            jobs = Jobs.model_validate_json(message)
            require(json.loads(next(events)) == {"phase": "done"}, "文档进程未正常完成")
            return jobs, sent
        require(event["tick"] is True, "实测进度格式错误")
        previous = now
        if now >= next_sample:
            send(meter, b'{"tick":true}')
            client.sample()
            sent += 1
            next_sample = now + interval


def _round(
    client: Client, doc: Process, users: int, before: Point
) -> tuple[dict[str, object], int]:
    driver, meter = client.driver, client.meter
    with control_window(before[0]):
        client.sample()
        interval = _baseline(meter)
        send(driver, b"go")
        require(receive(driver, 32) == b"active\n", "尚未完成首批并发预览")
        send(doc, b"go")
    jobs, sent = _observe(client, doc, interval)
    send(driver, b"stop")
    browser = Browser.model_validate_json(receive(driver, MAX_PACKET, 20))
    browser_clock = (client.initial, handshake(driver))
    with control_window(browser_clock[1][0]):
        document_clock = (before, handshake(doc))
        send(meter, _combine(browser, jobs, users, browser_clock, document_clock))
        client.sample()
        result = json.loads(receive(meter))
        require(result["group"] == "app" and result["users"] == users, "采样组别不匹配")
        require(result["samples"] == len(client.frames) == sent + 2, "采样次数不匹配")
        require(result["interactions"] == len(browser.interactions), "交互次数不匹配")
        result["clock"] = {
            "browser": browser_clock,
            "document": document_clock,
            "interactionsMs": browser.interactions,
            "jobsMs": {job.kind: [job.started, job.finished] for job in jobs.jobs},
        }
        result["client"], code = client.finish(doc)
    return result, code


def _experiment(project: str, env: dict[str, str], sample: bytes, users: int) -> int:
    report = sys.stdin.buffer.read(MAX_PACKET)
    approval = verified_report(report)
    require(approval.driver is not None, "缺核准驱动摘要")
    require(
        approval.comparisons[approval.selected].matched > 0
        and all(record.fields == len(FIELDS) for record in approval.comparisons.values()),
        "缺同一组核验字段或选定候选无有效命中",
    )
    packet = json.dumps(
        {
            "sample": base64.b64encode(sample).decode(),
            "report": base64.b64encode(report).decode(),
            "users": users,
        }
    ).encode()
    require(len(packet) < MAX_PACKET, "核准证据包过长")
    meter = ["scripts/dev/measure.sh", "P3", "--project", project, "--group", "app"]
    meter.extend(["--roles", json.dumps(ROLES), "--users", str(users)])
    compose = _compose(project)
    with ExitStack() as stack:
        command = [*compose, "-e", "M0_CLIENT_SYNC=1", "p3-doc"]
        doc = stack.enter_context(owned_process(command, env))
        send(doc, packet)
        require(json.loads(receive(doc, 64, 240)) == {"phase": "ready"}, "文档尚未就绪")
        before = handshake(doc)
        with control_window(before[0]):
            web = stack.enter_context(owned_process([*compose, "p3-web"], env))
            send(web, packet)
            first = stack.enter_context(loopback(web, users))
            driver = stack.enter_context(driver_process(approval, env["HOME"], first))
            initial = handshake(driver)
        sampler = stack.enter_context(owned_process(meter, {**env, "M0_CLIENT_SYNC": "1"}))
        result, code = _round(Client(driver, sampler, initial), doc, users, before)
    emit(result)
    return code


def _compare(project: str, env: dict[str, str], sample: bytes) -> int:
    cmd = [
        *_compose(project),
        "--entrypoint",
        "/work/apps/api/.venv/bin/python",
        "p3-doc",
        "-B",
        "-m",
        "scripts.dev.m0.ocr",
    ]
    with owned_process(cmd, env) as child:
        output, _ = child.communicate(input=sample, timeout=240)
        require(child.returncode == 0, "候选对照进程未完成")
    score = Score.model_validate_json(output)
    require(score.manifest == env["M0_REPORT_SHA256"], "候选包摘要错误")
    emit(score.model_dump())
    return 0


def _expired(signum: int, frame: object) -> None:
    raise TimeoutError


def main() -> int:
    """命令行指定隔离项目及候选对照或人数。返回采样器原退出码，未验证抛 Missing。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--users", type=int, choices=[1, 2])
    modes.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    require(bool(PROJECT.fullmatch(args.project)), "需独立 m0-p3 项目名")
    require(bool(HASH.fullmatch(os.getenv("M0_REPORT_SHA256", ""))), "缺外部核准摘要")
    require(not SAMPLE.is_symlink() and not SAMPLE.parent.is_symlink(), "样本路径无效")
    sample = SAMPLE.read_bytes()
    require(digest(sample) == SAMPLE_HASH, "样本摘要不符")
    signal.signal(signal.SIGALRM, _expired)
    signal.alarm(DEADLINE_SECONDS)
    try:
        with TemporaryDirectory(prefix="m0-app-") as scratch:
            env = _environment(Path(scratch))
            if args.compare:
                return _compare(args.project, env, sample)
            return _experiment(args.project, env, sample, args.users)
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    sys.exit(guarded(main))
