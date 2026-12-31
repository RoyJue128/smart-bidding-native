"""仅向本次浏览器的匿名标准输入写入临时凭据，拒绝任意 URL 和外部驱动。
回环服务、文档任务和浏览器必须在同一栈生命周期内完成。
"""

import json
import os
import subprocess
from datetime import date
from pathlib import Path
from typing import Literal
from uuid import uuid4

from tests.m1.scenarios import _create
from tests.m2.expiry import _register
from tests.m2.service import Group
from tests.m2.wire import ASSETS, Asset, read
from tests.m5.prepare import prepare
from tests.m7.decisions import scan, start
from tests.m7.prepare import case, project
from tests.m7.probe import Probe
from tests.trial.controls import offline
from tests.trial.instance import Account
from tests.trial.journey import TITLE


def browser(
    mode: Literal["screens", "settings", "restart", "online", "published"],
    origin: str,
    owner: Account,
    identifier: int,
    control: int = 0,
) -> bytes | None:
    """在沙箱中按指定场景检查真实页面，只输出固定统计与内部断言行号。"""
    assert origin.startswith("http://127.0.0.1:") and owner.name.endswith("@example.com")
    payload = dict(
        origin=origin,
        account=owner.name,
        password=owner.password,
        project=str(identifier),
        control=str(control),
        clean="0",
    )
    env = {
        k: os.environ[k]
        for k in ("HOME", "PATH", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH")
        if k in os.environ
    }
    env.update(
        NODE_PATH=str(Path("apps/web/node_modules").resolve()), PLAYWRIGHT_NO_COPY_PROMPT="1"
    )
    target = "trialBrowser" if mode in ("screens", "published") else "trialSession"
    result = subprocess.run(
        ["node", "-r", "tsx/cjs", f"tests/e2e/{target}.ts", mode],
        env=env,
        input=json.dumps(payload).encode(),
        check=True,
        stdout=subprocess.PIPE if mode == "published" else None,
        timeout=720,
    )
    return result.stdout


def screens(group: Group, probe: Probe) -> None:
    """六阶段同一真实项目，每档视口都用已排版且有遗留风险的报告实态。"""
    for i in range(10):
        _create(
            group.first,
            uuid4(),
            f"回环样本{i:02}" + ("超长项目标题验收" * 6 if i % 2 else "隔离演练"),
        )
    inputs = prepare(group)
    doc = case(group, probe, project(group, inputs, TITLE))
    report = scan(group, start(group, doc.current))
    offline(group.first, report)
    asset = _register(group.first, date(2036, 6, 30), "独立回环测试证书", "CERT-UI")
    owner = Account(group.account.account, group.account.password)
    browser("screens", group.origin, owner, report.id, inputs.matched.id)
    updated = read(group.first.get(f"{ASSETS}/{asset.id}"), Asset)
    assert updated.revision == asset.revision + 1
