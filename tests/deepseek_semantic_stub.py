"""只按回环服务实际收到的匿名语义生成不同的合成回答，不读取调用前的领域对象。
请求仅在内存中检查，复用假认证、顺序记录和原替身，结果不代表真实模型表现。
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import NotRequired, TypedDict, cast

from tests.deepseek_stub import Stub, deepseek_stub


class _Row(TypedDict):
    ref: str
    cue: str
    topics: list[str]


class _Point(TypedDict):
    condition: NotRequired[list[str]]
    terms: list[str]
    kind: str


class _Data(TypedDict):
    facts: list[_Row]
    question: _Row
    points: list[_Point]


def _classification(row: _Row) -> dict[str, str]:
    terms = row["topics"]
    if row["cue"] == "unclassified":
        if "培训" in terms:
            return {"ref": row["ref"], "table": "supply", "section": "sec-11"}
        return {"ref": row["ref"], "table": "metadata", "section": "sec-07"}
    score = "72.00"
    if "不得" in terms or "不允许" in terms:
        score = "54.00"
    elif "120日" in terms:
        score = "63.00"
    return {"ref": row["ref"], "cue": row["cue"], "confidence": score}


def _summary(points: list[_Point], kind: str) -> set[str]:
    return {term for item in points if item["kind"] == kind for term in item["terms"]}


def _section(points: list[_Point]) -> str:
    goals = _summary(points, "title")
    evidence = _summary(points, "evidence")
    if "培训" in goals:
        body = "培训按岗位分组开展实操演练，考核结果记入培训档案。"
    elif "巡检" in goals:
        body = "按设备划分巡检范围，异常情况转交维护人员复查。"
    else:
        body = "接到故障通知后，记录故障现象并分派维修人员。"
    if "检测报告" in evidence:
        body += "复核时对照检测报告中的测试条件。"
    if "合同" in evidence:
        body += "交付范围以合同约定为核对依据。"
    for item in points:
        if item["kind"] == "requirement" and "condition" in item:
            return "评分要求：" + "".join(item["condition"]) + "。" + body
    return body


def _assistant(data: _Data, points: list[_Point]) -> object | None:
    terms = data["question"]["topics"]
    if "上调" in terms:
        return {"text": "上调报价后，请核对限价和分项合计。"}
    if "下调" in terms:
        return {"text": "下调报价后，请复核分项成本与漏项风险。"}
    if "不允许" in _summary(points, "requirement"):
        return {"text": "请核对分包禁令和适用范围。"}
    if "允许" in _summary(points, "requirement"):
        return {"text": "请先核实允许分包的条件和证明材料。"}
    return None


def _semantic(skill: str, data: _Data) -> object | None:
    if skill == "tender-clause-extract":
        return {"candidates": [_classification(row) for row in data["facts"]]}
    points = data.get("points", [])
    if skill == "assistant-message":
        return _assistant(data, points)
    if skill == "section-draft-writer" and points:
        return {"text": _section(points)}
    if skill == "deviation-table-draft":
        if "功率" in _summary(points, "parameter"):
            return {"text": "请在相同工况下对照功率测试报告。"}
        if "抗风" in _summary(points, "parameter"):
            return {"text": "请对照抗风试验的风速和检测方法。"}
    if skill == "gap-remediation-advisor" and points:
        if "原件" in _summary(points, "requirement"):
            return {"text": "请向材料保管人员申请核对原件。"}
        return {"text": "请核实复印件的签章要求。"}
    return None


@contextmanager
def semantic_stub(
    *, model: str | None = None, check: Callable[[bytes], bool] | None = None
) -> Iterator[Stub]:
    """返回回环替身，可选 check 仅在本次请求内检查匿名载荷，返回假时拒绝。"""
    with deepseek_stub(model=model) as stub:

        def inspect(body: bytes) -> bool:
            if check is not None and not check(body):
                return False
            envelope = json.loads(body)
            request = json.loads(envelope["messages"][1]["content"])
            sample = _semantic(request["skill"], cast(_Data, request["data"]))
            stub.content = json.dumps(sample) if sample else None
            return True

        stub.inspect = inspect
        try:
            yield stub
        finally:
            stub.content = None
            stub.inspect = None
