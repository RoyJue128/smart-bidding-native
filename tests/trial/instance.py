"""仅在全新私有目录用回环端口启动持久验收，退出保留本轮实例及命名卷。
通过专属无回显终端完成建号，凭据不经过参数、环境、日志或磁盘文件。
"""

import os
import secrets
import select
import socket
import subprocess
import sys
import termios
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp
from time import monotonic

import httpx

HOST = "127.0.0.1"
INIT = "scripts/dev/init_account.py"
START = "scripts/dev/start-local.sh"
STOP = "scripts/dev/stop-local.sh"


@dataclass(frozen=True, repr=False)
class Account:
    name: str
    password: str


@dataclass(frozen=True, repr=False)
class Instance:
    origin: str
    env: dict[str, str]
    owner: Account
    peer: Account


def _account() -> Account:
    return Account(secrets.token_hex(8) + "@example.com", secrets.token_urlsafe(22))


def fresh() -> Instance:
    """只允许无 .env 验收树，自行生成空的唯一实例目录，拒绝外部实例和端口。"""
    assert not os.path.lexists(".env") and sys.version_info[:2] == (3, 12)
    with socket.socket() as reservation:
        reservation.bind((HOST, 0))
        port = str(reservation.getsockname()[1])
    folder = mkdtemp(prefix="bid-trial-persist-")
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "UV_CACHE_DIR") if k in os.environ}
    env.update(
        BID_LOCAL_DIR=folder,
        BID_LOCAL_PORT=port,
        DEEPSEEK_API_KEY="",
        DEEPSEEK_BASE_URL="",
        DEEPSEEK_MODEL="",
        UV_OFFLINE="1",
        UV_NO_PYTHON_DOWNLOADS="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        COREPACK_ENABLE_NETWORK="0",
        PYTHONDONTWRITEBYTECODE="1",
    )
    print("独立验收目录", folder, flush=True)
    return Instance(f"http://{HOST}:{port}", env, _account(), _account())


def _exchange(fd: int, markers: list[tuple[str, str]]) -> None:
    deadline = monotonic() + 120
    for prompt, value in markers:
        data = bytearray()
        while not data.endswith(prompt.encode()):
            assert (
                len(data) < 4096 and select.select([fd], [], [], max(0, deadline - monotonic()))[0]
            )
            batch = os.read(fd, 1024)
            assert batch
            data += batch
        assert not termios.tcgetattr(fd)[3] & termios.ECHO
        payload = value.encode() + b"\n"
        assert os.write(fd, payload) == len(payload)


def _wait_for_account(
    child: subprocess.Popen[bytes], master: int, prompts: list[tuple[str, str]]
) -> None:
    try:
        _exchange(master, prompts)
        assert child.wait(timeout=300) == 0
    finally:
        if child.poll() is None:
            child.terminate()


def _enroll(instance: Instance, peer: bool) -> None:
    member = instance.peer if peer else instance.owner
    prompts = [("首位管理员邮箱：", member.name)]
    if peer:
        prompts = [
            ("管理员邮箱：", instance.owner.name),
            ("当前管理员密码：", instance.owner.password),
            ("目标账号邮箱：", member.name),
        ]
    prompts.extend(
        [
            ("新密码（至少 12 个字符，最多 72 字节）：", member.password),
            ("再次输入新密码：", member.password),
        ]
    )
    master, slave = os.openpty()
    try:
        command = [sys.executable, INIT] + (["--add"] if peer else [])
        with subprocess.Popen(
            command,
            env=instance.env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
        ) as child:
            _wait_for_account(child, master, prompts)
    finally:
        os.close(master)
        os.close(slave)


def enroll(instance: Instance) -> None:
    """先初始化管理员，再以其授权追加同组织专员。"""
    _enroll(instance, False)
    _enroll(instance, True)


def session(instance: Instance) -> httpx.Client:
    """只创建独立实例同源客户端，不使用代理，不跟随重定向。"""
    return httpx.Client(
        base_url=instance.origin,
        headers={"Origin": instance.origin},
        timeout=httpx.Timeout(150, connect=5),
        trust_env=False,
        follow_redirects=False,
    )


def sign(client: httpx.Client, member: Account) -> None:
    """通过公开登录入口认证临时成员。"""
    reply = client.post("/login", json={"account": member.name, "password": member.password})
    assert reply.status_code == 200 and client.get("/api/sessions/current").json() == reply.json()


def _command(instance: Instance, command: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        command,
        env=instance.env,
        stdin=subprocess.DEVNULL,
        timeout=360,
        capture_output=True,
        check=False,
    )


@contextmanager
def active(instance: Instance) -> Iterator[None]:
    """只启停本次新建实例，核对健康、未授权拒绝和账号操作排他锁。"""
    assert Path(instance.env["BID_LOCAL_DIR"]).is_dir()
    result = _command(instance, [START])
    assert result.returncode == 0
    try:
        assert (instance.origin + "/login").encode() in result.stdout
        with session(instance) as client:
            assert client.get("/health").status_code == 200
            assert client.get("/login").status_code == 200
            assert client.get("/api/sessions/current").status_code == 401
        blocked = _command(instance, [sys.executable, INIT, "--reset"])
        assert blocked.returncode != 0 and "本实例已运行".encode() in blocked.stderr
        yield
    finally:
        stopped = _command(instance, [STOP])
        assert stopped.returncode == 0 and "数据保留".encode() in stopped.stdout
        with socket.socket() as test:
            test.settimeout(2)
            assert test.connect_ex((HOST, int(instance.env["BID_LOCAL_PORT"]))) != 0
