# 启停限于同一私有目录。通过目录锁和随机运行代号协调，不依赖 PID 或端口扫描。
# 父进程只通过私有套接字转交三项配置，通用子进程只能继承白名单环境。
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

from scripts.dev.local_stack import LOCAL
from scripts.dev.persistent_stack import STATE, PersistentStack, running
from scripts.dev.persistent_state import (
    CONTROL,
    MODEL_KEYS,
    ROOT,
    STOP,
    InUse,
    LocalError,
    directory,
    exclusive,
    local_port,
    publish,
    read_private,
    settings,
)

START_TIMEOUT = 300
STOP_TIMEOUT = 150
LOOPBACK = "127.0.0.1"
READY = b"OK"
FAILED = "未能启动，请检查本机 Docker、离线镜像、依赖和迁移后重试。"
TOOLS = "本地依赖或构建不可用，请核对 Node 24.22.3、pnpm 11.28.5 和手册准备步骤。"


def _environment() -> dict[str, str]:
    keys = ("HOME", "TMPDIR", "BID_LOCAL_DIR", "BID_LOCAL_PORT", "UV_CACHE_DIR")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    candidates = (
        ROOT / "apps/web/build/runtime/bin",
        Path.home() / ".local/share/smart-bidding-native/runtime/bin",
        Path.home() / ".nvm/versions/node/v24.22.3/bin",
    )
    paths = [str(path) for path in candidates if path.is_dir()]
    paths.extend(item for item in os.get_exec_path() if os.path.isabs(item) and item not in paths)
    return {
        **env,
        "PATH": os.pathsep.join(paths),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "UV_OFFLINE": "1",
        "UV_NO_PYTHON_DOWNLOADS": "1",
        "COREPACK_ENABLE_NETWORK": "0",
        "npm_config_offline": "true",
    }


def _check_tools() -> None:
    try:
        subprocess.run(
            ["/bin/bash", "scripts/dev/persistent_tools.sh"],
            env=_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise LocalError(TOOLS) from None


def _serve(channel: socket.socket, folder: Path, listener: socket.socket) -> None:
    from scripts.dev.persistent_application import model, serve

    with channel.makefile("rb") as source:
        overrides = json.load(source)
    engine = model(settings(ROOT / ".env", overrides))
    _check_tools()
    generation = uuid4().hex
    with running(folder, create=True) as stack:
        (folder / STOP).unlink(missing_ok=True)
        publish(folder / CONTROL, generation)
        serve(stack, listener, engine, folder, generation, lambda: channel.sendall(READY))
    _clear(folder)


def _daemon(channel: socket.socket) -> None:
    folder = directory(create=True)
    with exclusive(folder, process_lifetime=True), socket.socket() as listener:
        try:
            # 允许重启复用已关闭连接的 TIME_WAIT 端口，不启用共享监听。
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((LOOPBACK, local_port()))
            listener.listen()
        except OSError:
            raise LocalError("本机端口不可用，请检查占用或更换 BID_LOCAL_PORT。") from None
        _serve(channel, folder, listener)


def _child() -> int:
    with socket.socket(fileno=os.dup(0)) as channel:
        try:
            _daemon(channel)
            return 0
        except LocalError as error:
            channel.sendall(str(error).encode())
        except Exception:
            channel.sendall(FAILED.encode())
    return 1


def _start() -> None:
    port = local_port()
    values = {key: os.environ.pop(key) for key in MODEL_KEYS if key in os.environ}
    parent, child = socket.socketpair()
    with parent, child:
        subprocess.Popen(
            [sys.executable, "-E", "-B", "-m", "scripts.dev.persistent_local", "_serve"],
            cwd=ROOT,
            env=_environment(),
            stdin=child.fileno(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        child.close()
        parent.settimeout(START_TIMEOUT)
        parent.sendall(json.dumps(values).encode())
        parent.shutdown(socket.SHUT_WR)
        reply = parent.recv(4096)
        if reply != READY:
            raise LocalError(reply.decode() or FAILED)
    print(f"本机工作台已启动，请在浏览器打开 {LOCAL}{port}/login")


def _clear(folder: Path) -> None:
    for name in (STOP, CONTROL):
        (folder / name).unlink(missing_ok=True)


def _stopped(folder: Path) -> bool:
    try:
        with exclusive(folder):
            if (folder / STATE).exists():
                PersistentStack(folder).close()
                _clear(folder)
            return True
    except InUse:
        return False


def _stop() -> None:
    try:
        folder = directory(create=False)
    except FileNotFoundError:
        print("本机工作台未启动。")
        return
    if _stopped(folder):
        print("本机工作台已停止，数据保留。")
        return
    try:
        generation = read_private(folder / CONTROL)
    except FileNotFoundError:
        raise LocalError("正在启动或维护，请等当前操作完成后再停止。") from None
    publish(folder / STOP, generation)
    print("正在停止本机服务，请等待数据库写入完成。", flush=True)
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline:
        if _stopped(folder):
            print("本机工作台已停止，数据保留。")
            return
        time.sleep(0.2)
    raise LocalError("尚未确认停机，请检查当前实例和本机 Docker 后重试。")


def main(arguments: list[str]) -> int:
    """执行唯一的启停操作，等待就绪或确认停机。任何错误返回非零和固定提示。"""
    os.umask(0o077)
    try:
        if arguments == ["_serve"]:
            return _child()
        if arguments == ["start"]:
            _start()
        elif arguments == ["stop"]:
            _stop()
        else:
            raise LocalError("请使用 start-local.sh 或 stop-local.sh。")
    except LocalError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (Exception, KeyboardInterrupt):
        print(
            "未确认操作完成，请检查本机 Docker 和数据目录，再运行 stop-local.sh。", file=sys.stderr
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
