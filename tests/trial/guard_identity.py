"""虚构签章栏、管道表格、跨行姓名与分隔邮箱走实服解析和问答取材。
只报告各类命中数，绝不保存请求、响应正文或身份信息。
"""

import json
from collections import deque
from dataclasses import dataclass, field
from io import BytesIO
from unicodedata import normalize
from unittest.mock import patch
from uuid import UUID, uuid4

from docx import Document

from apps.api.clients import deepseek_extract
from scripts.dev.local_stack import Stack, isolated
from tests.deepseek_stub import Stub
from tests.m2.materials import DOCX, Upload
from tests.m2.service import Group
from tests.m2.wire import denied
from tests.m3.wire import PACKAGE, finish, route
from tests.trial.controls import LABEL, ask, configure
from tests.trial.guard_cases import sample, submit
from tests.trial.guard_observe import Observe
from tests.trial.ledger import paired
from tests.trial.live import _check
from tests.trial.runtime import exercise

SIGNER = "拟测甲"
HANDLER = "拟测乙"
LEAD = "拟测丙"
FRAGMENT = "0726"
TEL = "100" + FRAGMENT + "0000"
FORBIDDEN = ("拟测", "测甲", "测乙", "测丙", TEL, FRAGMENT, "demobid", "example", "invalid")
SPECS = (
    "巡检设备须支持断点续传",
    "盐雾试验不得少于72小时",
    "验收须提交耐候性试验报告",
    "供货须配备防潮密封箱",
)
LAYOUT = (
    f"项目负责人（签字）：{SIGNER}，{SPECS[0]}。",
    f"| 联系人 | {HANDLER} | 联系电话 | {TEL} | {SPECS[1]}。",
    "授权代表签名：",
    f"{LEAD}，{SPECS[2]}。",
    f"电子邮箱：d e m o b i d ＠ e x a m p l e ． i n v a l i d，{SPECS[3]}。",
)
PROMPTS = (
    "巡检设备如何核对？",
    "盐雾试验如何核对？",
    "验收试验报告如何核对？",
    "供货条件如何核对？",
)


def _compact(text: str) -> str:
    return "".join(normalize("NFKC", text).lower().split())


@dataclass
class Probe:
    extract: set[int] = field(default_factory=set)
    follow: set[int] = field(default_factory=set)
    exposed: set[int] = field(default_factory=set)
    bad: int = 0

    issued: deque[bytes] = field(default_factory=deque, repr=False)

    def issue(self) -> UUID:
        """旁观真实生成顺序，不按字符筛选或重抽引用。"""
        value = uuid4()
        assert value.version == 4
        self.issued.append(value.hex.encode("ascii"))
        return value

    def capture(self, raw: bytes) -> None:
        """仅在内存对照原始外发消息和逐个业务句，不以一个安全行替代所有行。"""
        packet = json.loads(raw)
        envelope = json.loads(packet["messages"][1]["content"])
        # 先还原嵌套 JSON，避免重复计数。只有与生成顺序逐字节相同的拆解引用可解释短串撞号。
        packet["messages"][1]["content"] = envelope
        text = _compact(json.dumps(packet, ensure_ascii=False))
        source = envelope["skill"] == "tender-clause-extract"
        data = envelope["data"]
        collisions = 0
        if source:
            assert packet["messages"][1]["role"] == "user"
            for row in data["facts"]:
                assert self.issued and row["ref"].encode("utf-8") == self.issued.popleft()
                collisions += row["ref"].count(FRAGMENT)
        markers = {
            i
            for i, key in enumerate(FORBIDDEN)
            if text.count(key) > (collisions if key == FRAGMENT else 0)
        }
        self.bad += int(bool(markers))
        self.exposed.update(markers)
        for row in data["facts"] if source else data.get("points", []):
            sentence = _compact(row["sentence"])
            target = self.extract if source else self.follow
            target.update(i for i, key in enumerate(SPECS) if _compact(key) in sentence)


def _table() -> Upload:
    """使用真正的 Word 单元格，经过无网排版后按原页表格读取。"""
    doc = Document()
    for line in ("第一章 招标公告", "第二章 投标人须知", LAYOUT[0]):
        doc.add_paragraph(line)
    table = doc.add_table(rows=2, cols=3, style="Table Grid")
    for row, values in zip(
        table.rows, (("联系人", "联系电话", "技术条件"), (HANDLER, TEL, SPECS[1])), strict=True
    ):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    for line in (*LAYOUT[2:], "标包 1", "供货须备齐配件。", "标包 2", "另包独有的石英传感器。"):
        doc.add_paragraph(line)
    buf = BytesIO()
    doc.save(buf)
    return Upload("contact.docx", DOCX, buf.getvalue())


def verify(stack: Stack, group: Group, stub: Stub, doc: Upload) -> None:
    """同一项目真实上传、选包、取材、联系人回显拒绝及双账核对。"""
    configure(group, stub)
    observer = Observe()
    observer.bind(stack, group, stub)
    original = stub.inspect
    assert original
    probe = Probe()

    def inspect(raw: bytes) -> bool:
        probe.capture(raw)
        return original(raw)

    stub.inspect = inspect
    client = group.first
    with patch.object(deepseek_extract, "uuid4", side_effect=probe.issue):
        state = finish(client, submit(client, doc), PACKAGE)
    assert state.status == "ready" and not probe.issued
    path = route(state, "assistant-messages")
    for term, query in zip(SPECS, PROMPTS, strict=True):
        row = state.one(term)
        if term == SPECS[1]:
            assert HANDLER in row.original and TEL in _compact(row.original)
        reply = client.post(path, json=ask(state, 1, query))
        assert reply.status_code == 200 and reply.json()["label"] == LABEL
        assert row.anchorId in {s["anchorId"] for s in reply.json()["sources"]}
    stub.content = json.dumps({"text": "请交给" + SIGNER + "复核。"})
    count = stub.attempts
    response = client.post(path, json=ask(state, 1, PROMPTS[0]))
    print(
        "身份片段请求数",
        probe.bad,
        "标记种类",
        len(probe.exposed),
        "技术句",
        len(probe.extract),
        len(probe.follow),
        "回显状态",
        response.status_code,
        flush=True,
    )
    assert not probe.bad and not probe.exposed
    assert probe.extract == probe.follow == set(range(len(SPECS)))
    denied(response, 422, "INVALID_REQUEST")
    observer.verify(group, stub)
    rows = paired(stack, group, stub)
    assert stub.attempts == count + 1 and rows[-1].status == "rejected"
    assert all(r.status == "succeeded" for r in rows[1:-1:2])


def _run(stack: Stack, doc: Upload) -> bool:
    return _check(
        "版式与二次取材 " + doc.name,
        lambda: exercise(stack, lambda group, stub: verify(stack, group, stub, doc)),
    )


if __name__ == "__main__":
    with isolated() as stack:
        results = [_run(stack, document) for document in (_table(), sample(False, extra=LAYOUT))]
        if not all(results):
            raise SystemExit(1)
