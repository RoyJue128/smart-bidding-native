"""以真实选包任务对照同章和跨章回退，只用临时数据库和回环 HTTP 替身。
只记录批量、状态和计数，不保存请求体、响应体、文档或登录信息。
"""

import json
from dataclasses import dataclass, field

from scripts.dev.local_stack import Stack, isolated
from tests.deepseek_stub import Stub
from tests.m2.materials import Upload, pdf
from tests.m2.service import Group
from tests.m3.wire import tables
from tests.trial.controls import configure
from tests.trial.guard_cases import submit, terminal
from tests.trial.ledger import inspect, paired
from tests.trial.live import _check
from tests.trial.runtime import exercise

NOTICE = "部分批次已由本机规则兜底，请重点核对"
SKILL = "tender-clause-extract"
MARKS = ("防潮", "低温", "接地", "防雷")
LIMIT = 40


def chapters() -> Upload:
    """四章各有一个能从原文独立定位的条件。第三章另含强制红线。"""
    return pdf(
        "chapters",
        ("第一章", "1.1 技术参数须有防潮说明。"),
        ("第二章", "2.1 技术参数须有低温说明。"),
        ("第三章", "3.1 技术参数须有接地说明。", "3.2 ★未附接地证明即否决。"),
        ("标包 1", "第四章", "4.1 技术参数须有防雷说明。"),
        ("标包 2", "第五章", "5.1 技术参数须有第二包特有证明。"),
    )


def long_chapter() -> Upload:
    """单章 265 条显式要求，按原件顺序跨七批，不能以整章回退。"""
    lines = tuple(f"1.{n} 技术参数须有防护说明第{n}项。" for n in range(1, 266))
    return pdf(
        "long",
        ("标包 1", "第一章"),
        *(lines[i : i + 7] for i in range(0, len(lines), 7)),
        ("标包 2", "第二章", "2.1 供货清单须有第二包特有证明。"),
    )


@dataclass
class Probe:
    stack: Stack
    group: Group
    stub: Stub
    broken: int
    sizes: list[int] = field(default_factory=list)

    def receive(self, raw: bytes) -> bool:
        """按实收序号注入一个结构损坏响应，其他批由旧替身按当前引用作答。"""
        assert inspect(self.stack, self.group, self.stub)(raw)
        packet = json.loads(json.loads(raw)["messages"][1]["content"])
        assert packet["skill"] == SKILL and len(raw) <= 128 * 1024
        self.sizes.append(len(packet["data"]["facts"]))
        self.stub.body = b"{}" if len(self.sizes) == self.broken else None
        return True

    def run(self, long: bool) -> None:
        """完成任务后再核对逐笔账、好批低置信及坏批逐条待核。"""
        configure(self.group, self.stub)
        self.stub.inspect = self.receive
        ticket = submit(self.group.first, long_chapter() if long else chapters())
        job = terminal(self.group.first, ticket)
        rows = paired(self.stack, self.group, self.stub)
        outcomes = [row.status for row in rows[1::2]]
        print("sizes", self.sizes, "terminal", outcomes, flush=True)
        assert job.status == "succeeded" and job.progress == 100 and NOTICE in job.step
        assert all(0 < size <= LIMIT for size in self.sizes)
        assert outcomes == (
            ["succeeded", "rejected"] + ["succeeded"] * 5
            if long
            else ["succeeded", "succeeded", "rejected", "succeeded"]
        )
        if long:
            assert self.sizes == [40] * 6 + [25]
            assert [r.segment.split(":")[-1] for r in rows[::2]] == [f"b{i}" for i in range(1, 8)]
        state = tables(self.group.first, ticket)
        assert state == tables(self.group.first, ticket) and state.job == ticket.job
        assert state.status == "ready" and state.package == "1"
        tokens = tuple(f"防护说明第{i}项" for i in range(1, 266)) if long else MARKS
        for index, token in enumerate(tokens, 1):
            row = state.one(token + ("说明" if not long else ""))
            fallback = 41 <= index <= 80 if long else index == 3
            assert row.model_dump()["fallback"] is fallback and not row.isolated
            assert row.page and row.bbox and row.manual and not row.confirmed
            assert row.source == ("rule" if fallback else "ai")
            assert row.confidence == (None if fallback else "72.00")
        if not long:
            hard = state.one("未附接地")
            assert hard.critical and hard.risk == "red" and hard.manual


def run(stack: Stack, long: bool) -> None:
    """新组织分别验证两种批序，单次故障不应改变下一批的来源。"""
    exercise(stack, lambda group, stub: Probe(stack, group, stub, 2 if long else 3).run(long))


if __name__ == "__main__":
    with isolated() as temporary:
        multi = _check("多章第三批", lambda: run(temporary, False))
        single = _check("同章中间批", lambda: run(temporary, True))
        if not (multi and single):
            raise SystemExit(1)
