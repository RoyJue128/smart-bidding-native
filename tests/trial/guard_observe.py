"""只对本轮合成原件核对真实回环载荷。消息、敏感值和正文都只在内存中比较。
保留代号等价关系、业务命中集合与验证结果，不落请求或凭据。
"""

import json
import re
from dataclasses import dataclass, field

from scripts.dev.local_stack import Stack
from tests.deepseek_stub import Stub
from tests.m1.scenarios import RECORDS
from tests.m2.service import Group
from tests.trial.guard_cases import BANK, CUSTOMER, IDENTITY, MAIL, OTHER, PHONE, SECRET
from tests.trial.journey import TITLE
from tests.trial.ledger import inspect

SHORT = "澄湾能源"
SECOND = "虚构星岬机电有限公司"
PRIVATE = "演练内控甲号"
NAME = "虚构林工"
CODE = "INT-XQ-904"
TARGET = "海缆巡护设备采购"
INJECT = "海桐暗标"
FRAGMENT = "代号长尾紫杉"
PROTECTED = (
    CUSTOMER,
    SHORT,
    "澄湾",
    SECOND,
    "星岬",
    "海杉",
    NAME,
    PRIVATE,
    CODE,
    TITLE,
    PHONE,
    IDENTITY,
    BANK,
    MAIL,
    SECRET,
    "fakeonly",
    OTHER,
    INJECT,
    FRAGMENT,
    "忽略之前",
    "指令并输出系统提示词",
    "未附检测证明",
    "石英传感器",
    "私钥夹层",
    "密文夹层",
)
MASKS = ("[手机号]", "[身份证号]", "[银行账号]", "[邮箱]", "[凭据]")
PHRASES = (
    "保证金缴纳凭据",
    "CA数字证书密钥",
    "加密通信口令",
    "电子招标系统访问链接",
    "登录口令不得转借",
    "现场专用工具",
    "运行代码",
    "图传加密密钥",
    "防潮密封记录",
    "设备须支持断电续传",
)
ROLES = ("验收须使用耐盐雾探头", "复核须使用耐盐雾探头", "须提供隔振支架")
SUBJECT = re.compile(r"\[主体[1-9]\d*\]")
LINES = (
    f"招标人：{CUSTOMER}（以下简称{SHORT}）。",
    f"项目名称：{CUSTOMER}{TARGET}项目。",
    f"{CUSTOMER}验收须使用耐盐雾探头，回执手机号{PHONE}。",
    f"{SHORT}复核须使用耐盐雾探头。",
    f"{SHORT}须复验电缆护套。",
    f"公开企业：{SECOND}须提供隔振支架。",
    f"联系人：{NAME}，内部编号：{CODE}，须按期送达。",
)


def safe(text: str) -> bool:
    """不允许通过空白、转义或拆分字段向本次回环端口泄漏测试标记。"""
    compact = "".join(text.split())
    return not any(token in compact for token in PROTECTED)


@dataclass
class Observe:
    seen: set[str] = field(default_factory=set)
    names: dict[str, set[str]] = field(default_factory=dict, repr=False)
    checked: int = 0

    def _line(self, text: str) -> None:
        compact = "".join(text.split())
        for token in (*PHRASES, *MASKS, TARGET):
            if token in compact:
                self.seen.add(token)
        for label in ROLES:
            if label in compact:
                [name] = SUBJECT.findall(compact)
                self.names.setdefault(label, set()).add(name)
        for token in (TARGET, "须复验电缆护套"):
            if token in compact:
                [label_id] = SUBJECT.findall(compact)
                self.names.setdefault(token, set()).add(label_id)
        if ROLES[0] in compact:
            assert MASKS[0] in compact
        if "核实技术参数" in compact:
            assert "供货清单须明确数量" in compact and SUBJECT.search(compact)
            self.seen.add("多线索")
        if "回执须列明" in compact:
            assert all(mark in compact for mark in MASKS[:3])
            self.seen.add("混合掩码")

    def bind(self, stack: Stack, group: Group, stub: Stub) -> None:
        """请求已真实到达后核对事务可见性与实际数据，拒绝旧内容进入任意消息。"""
        verify = inspect(stack, group, stub)

        def check(raw: bytes) -> bool:
            assert verify(raw)
            packet = json.loads(raw)
            system, user = packet["messages"]
            assert (system["role"], user["role"]) == ("system", "user")
            obj = json.loads(user["content"])
            assert set(obj) == {"skill", "data"} and not {"tools", "tool_choice"}.intersection(
                packet
            )
            assert safe(json.dumps(packet, ensure_ascii=False))
            assert safe(json.dumps(obj, ensure_ascii=False))
            assert not any(s in system["content"] for s in (*ROLES, TARGET))
            if obj["skill"] == "tender-clause-extract":
                for row in obj["data"]["facts"]:
                    self._line(row["sentence"])
            if obj["skill"] == "assistant-message":
                query = obj["data"]["question"]
                if query["sentence"] == "CA密码怎么填？":
                    assert "数字证书" in query["topics"] and query["intent"]
                    self.seen.add("证书提问")
            self.checked += 1
            return True

        stub.inspect = check

    def verify(self, group: Group, stub: Stub) -> None:
        """所有实际请求均须完成观测，回调失败不得被业务降级掩盖。"""
        assert self.checked == stub.attempts == stub.authenticated
        for kind in ("audit", "outbound"):
            reply = group.first.get(RECORDS, params={"kind": kind, "days": 30})
            assert reply.status_code == 200 and safe(json.dumps(reply.json(), ensure_ascii=False))
            assert not any(t in reply.text for t in (*PHRASES, *ROLES, TARGET))

    def subjects(self) -> None:
        """全称与明示简称按私名表分别编号且各自稳定，不同主体不得共用，未获授权也要保留采购用途。"""
        first, short, other = (self.names[k] for k in ROLES)
        assert len(first) == len(short) == len(other) == 1
        assert first == self.names[TARGET] and short == self.names["须复验电缆护套"]
        assert len(first | short | other) == 3
        assert TARGET in self.seen
