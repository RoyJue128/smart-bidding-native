"""本轮工作台 API 独立进程。父进程可关停并以同一隔离库重新装配。
使用匿名管道传递进程控制信号，不接收外部地址、配置文件或命令。
"""

import asyncio
import os
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from multiprocessing import get_context
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from apps.api.main import create_workbench
from scripts.dev.local_stack import Stack

HOST = "127.0.0.1"
READY_SECONDS = 20
SHUTDOWN_SECONDS = 15


def application(stack: Stack, origin: str) -> FastAPI:
    """从本轮临时栈装配工作台，缺资产或依赖时直接失败。"""
    return create_workbench(
        origin=origin,
        web_root=Path("apps/web/dist").resolve(),
        database_url=stack.database,
        auth_url=stack.auth,
        anon=stack.token("anon"),
        storage_url=stack.storage,
        storage_token=stack.token("service_role"),
    )


async def _serve(channel: Connection, sock: socket.socket, app: FastAPI, origin: str) -> None:
    config = uvicorn.Config(
        app,
        access_log=False,
        log_config=None,
        proxy_headers=False,
        timeout_graceful_shutdown=5,
        ws="none",
    )
    server = uvicorn.Server(config)
    running = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started:
            if running.done():
                raise RuntimeError("工作台未就绪")
            await asyncio.sleep(0.05)
        channel.send_bytes(origin.encode("ascii"))
        while not channel.poll():
            if running.done():
                raise RuntimeError("工作台提前退出")
            await asyncio.sleep(0.05)
        if channel.recv_bytes(8) != b"close":
            raise RuntimeError("控制帧无效")
    finally:
        server.should_exit = True
        await running


def _worker(channel: Connection, stack: Stack) -> None:
    # 重启必须丢弃应用内会话和执行器，只能通过数据库找回任务。
    with channel, socket.socket() as sock:
        sock.bind((HOST, 0))
        origin = f"http://{HOST}:{sock.getsockname()[1]}"
        asyncio.run(_serve(channel, sock, application(stack, origin), origin))


def _close(process: BaseProcess, channel: Connection) -> None:
    try:
        if process.is_alive():
            channel.send_bytes(b"close")
    finally:
        process.join(SHUTDOWN_SECONDS)
        if process.is_alive():
            process.kill()
            process.join(5)
        if process.exitcode != 0:
            raise RuntimeError("工作台未正常退出")
        process.close()


@contextmanager
def server(stack: Stack) -> Iterator[str]:
    """启动隔离栈对应的工作台，返回回环地址。启动、回收或子进程异常均报错。"""
    if os.environ.get("M1_LOCAL") != "1" or not __debug__:
        raise RuntimeError("仅允许显式本地联调并保留断言")
    context = get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_worker, args=(child, stack))
    with parent, child:
        process.start()
        child.close()
        try:
            if not parent.poll(READY_SECONDS):
                raise RuntimeError("工作台启动超时")
            yield parent.recv_bytes(64).decode("ascii")
        finally:
            _close(process, parent)
