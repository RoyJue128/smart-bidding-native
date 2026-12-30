"""启动只绑定回环的临时演练库及沙箱浏览器，退出时回收本轮资源。
不提供固定密码，不保存身份，不修改其他工作树或已有项目。
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import httpx
from fastapi import FastAPI

from scripts.dev.init_account import Account, create_account
from scripts.dev.local_stack import Stack, isolated
from tests.m1.scenarios import PROJECTS, signed_in
from tests.m2.service import _member
from tests.m2.wire import LOGS
from tests.m4.runtime import location
from tests.m7.live import rehearsal
from tests.m7.runtime import Adapters, exercise, serve
from tests.m7.samples import export_inputs
from tests.m7.seed import seed

BROWSER = "scripts/dev/demo_browser.mjs"
ARTEFACT = Path("apps/api/build/api.zip")
SKILLS = (
    "tender-clause-extract",
    "gap-remediation-advisor",
    "deviation-table-draft",
    "outline-planner",
    "section-draft-writer",
    "consistency-and-placeholder-scan",
    "supervisor-review-brief",
)


def verify_bundle() -> None:
    """比较离线演示使用的七份说明和实际打包模块。缺文件或有旧版本时拒绝启动。"""
    skills = {f"bidding-skills/{key}/SKILL.md" for key in SKILLS}
    sources = {"apps/api/main.py"}
    for layer in ("routers", "services", "domain", "clients", "repositories"):
        sources.update(str(p) for p in Path("apps/api", layer).rglob("*.py"))
    with ZipFile(ARTEFACT) as bundle:
        names = bundle.namelist()
        assert len(names) == len(set(names)) and set(names) == skills | sources
        for name in names:
            entry = Path(name)
            assert not entry.is_symlink() and entry.read_bytes() == bundle.read(name)


def _browser(member: Account, origin: str, check: bool) -> None:
    info = {
        "origin": origin,
        "account": member.account,
        "password": member.password,
        "check": check,
    }
    env = {
        key: os.environ[key]
        for key in ("PATH", "HOME", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
        if key in os.environ
    }
    # 子进程只需要登录表单，不能继承服务端的栈配置或真实模型相关变量。
    subprocess.run(
        ["node", BROWSER],
        input=json.dumps(info).encode(),
        env=env,
        check=True,
        timeout=90 if check else None,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _prepare(stack: Stack, origin: str, check: bool) -> None:
    member = create_account(stack)
    with signed_in(origin, _member(member)) as client:
        client.timeout = httpx.Timeout(150, connect=5)
        seed(client)
        assert client.get(PROJECTS).json() == []
        assert client.get(LOGS, params={"kind": "outbound", "days": 30}).json() == []
    print("材料已就绪，正在打开本机沙箱浏览器。", flush=True)
    _browser(member, origin, check)


def _trial(check: bool, folder: Path) -> None:
    kit = folder / "samples"
    export_inputs(kit)
    print(f"脱敏上传材料位于 {kit}", flush=True)
    with isolated() as stack:

        def run(app: FastAPI, origin: str) -> None:
            if not check:
                print(
                    f"本轮地址为 {origin}，请使用自动打开的窗口。关闭试用页即回收临时库。",
                    flush=True,
                )
            _prepare(stack, origin, check)

        serve(stack, Adapters(), run)
        if check:
            exercise(stack, rehearsal)
            print("本机演练库六阶段、双格式与归档复核通过。")


def main() -> int:
    """只接受可见试用或无头冷启动检查。前置条件、服务或清理失败返回非零。"""
    if not __debug__ or sys.argv[1:] not in ([], ["--check"]):
        return 2
    try:
        verify_bundle()
        with TemporaryDirectory(prefix="bid-trial-") as directory:
            _trial(bool(sys.argv[1:]), Path(directory))
    except KeyboardInterrupt:
        print("已中止本轮试用。", file=sys.stderr)
        return 130
    except Exception as error:
        print("演练停止于", location(error), file=sys.stderr)
        print("试用未完成。请核对构建版本、离线镜像、嵌入缓存及浏览器后重试。", file=sys.stderr)
        return 1
    print("本轮本机试用已结束，临时服务和样本已回收。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
