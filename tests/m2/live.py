"""只在本机临时栈上运行 M2 资料验收。真实文档路径与固定置信度路径互相独立。
仅通过匿名管道交接本轮身份和样本，失败时只报告校验位置。
"""

import json
import os
import select
import stat
import sys
from base64 import b64encode
from contextlib import redirect_stdout
from pathlib import Path
from typing import TextIO

from apps.api.clients.documents.parse import LocalDocuments
from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.domain.library import Embedder
from scripts.dev.local_stack import Stack, isolated
from tests.m2.assets import assets, replace_and_remove
from tests.m2.calibration import ControlledFields, calibrate
from tests.m2.expiry import expiry
from tests.m2.history import audit, history_bids
from tests.m2.leases import SlowFields, leases
from tests.m2.limits import verify_limits
from tests.m2.materials import history, scan
from tests.m2.retrieval import retrieval
from tests.m2.service import Group, exercise
from tests.test_library_rls import run_library_rls
from tests.test_ocr import BoundaryDocuments

UI_SECONDS = 480


def _browser(pipe: TextIO, group: Group) -> None:
    frame = {
        "origin": group.origin,
        "account": group.account.account,
        "password": group.account.password,
        "scan": b64encode(scan().body).decode("ascii"),
        "legacy": b64encode(history().body).decode("ascii"),
    }
    print(json.dumps(frame), file=pipe, flush=True)
    if not select.select([sys.stdin], [], [], UI_SECONDS)[0] or sys.stdin.buffer.read(1) != b"":
        raise RuntimeError("资料页面验收未按期结束")


def _library(group: Group, engine: Embedder, pipe: TextIO) -> None:
    target, distractor = assets(group)
    print("documents", file=pipe, flush=True)
    retrieval(group, engine, target, distractor)
    replace_and_remove(group, target)
    print("vectors", file=pipe, flush=True)
    history_bids(group)
    audit(group)
    print("history", file=pipe, flush=True)


def _run(stack: Stack, pipe: TextIO) -> None:
    documents, engine = LocalDocuments(), LocalEmbeddings()
    run_library_rls(stack)
    print("isolation", file=pipe, flush=True)
    exercise(stack, BoundaryDocuments(), engine, calibrate)
    exercise(stack, ControlledFields(), engine, lambda group: verify_limits(group.first))
    print("limits", file=pipe, flush=True)
    exercise(stack, ControlledFields(), engine, lambda group: expiry(group, engine))
    print("expiry", file=pipe, flush=True)
    fields = SlowFields()
    exercise(stack, fields, engine, lambda group: leases(group, fields))
    print("leases", file=pipe, flush=True)
    exercise(stack, documents, engine, lambda group: _library(group, engine, pipe))
    exercise(stack, documents, engine, lambda group: _browser(pipe, group))


def _pipe(stream: TextIO) -> bool:
    mode = os.fstat(stream.fileno()).st_mode
    return stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)


def _location(error: Exception) -> str:
    frame = error.__traceback__
    location = "live:0"
    while frame is not None:
        source = Path(frame.tb_frame.f_code.co_filename)
        if source.parent == Path(__file__).parent or source.name in {
            "local_stack.py",
            "init_account.py",
            "scenarios.py",
        }:
            location = f"{source.stem}:{frame.tb_lineno}"
        frame = frame.tb_next
    return location


def main() -> int:
    """仅允许由 M2 的受控子进程启动。依赖、证据或清理不完整均返回非零。"""
    if not (__debug__ and os.getenv("M2_LOCAL") == "1" and _pipe(sys.stdin) and _pipe(sys.stdout)):
        return 2
    control = sys.stdout
    with redirect_stdout(sys.stderr):
        try:
            with isolated() as stack:
                _run(stack, control)
        except Exception as error:
            print(json.dumps({"failure": _location(error)}), file=control, flush=True)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
