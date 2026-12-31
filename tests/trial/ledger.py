"""用独立只读连接核对回环 HTTP 与两笔账。只输出计数与固定事件，不落载荷。
发送到达时必须已经能看到 started，结束时按原组织、授权与型号配对。
"""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from uuid import UUID

from pydantic import TypeAdapter

from apps.api.domain.online import ASK
from scripts.dev.local_stack import Stack
from tests.deepseek_stub import Stub
from tests.m1.scenarios import LEDGER, RECORDS
from tests.m2.service import Group
from tests.trial.journey import BODY, TITLE

_SEGMENT = re.compile(r"v(\d+):s(\d+):j(\d+):l(\d+):d(\d+):p([1-9]\d*):b([1-9]\d*)")
_SHAPES = {
    "tender-clause-extract": {"facts"},
    "gap-remediation-advisor": {"rule", "risk", "missing"},
    "deviation-table-draft": {"rule", "risk", "missing"},
    "outline-planner": {"roots", "scores"},
    "section-draft-writer": {"category", "scores", "assets", "history", "facts"},
    "consistency-and-placeholder-scan": {"issues"},
    "supervisor-review-brief": {"checks"},
    ASK: {"stage", "facts", "sources", "question"},
}
_FORBID = (
    "165万元",
    "第二包特有",
    "故障响应时间不超过2小时",
    "培训服务方案",
    "设备巡检方案",
    "上调后如何核对",
    "下调后如何核对",
    "样本供应方",
    "样本检测中心",
    TITLE,
    BODY,
    "@example.com",
    "联络样例",
    "内部编号",
    "00000000000",
    "核对哪些条款",
    "488万元",
    "462.00",
)
_JOBS = {
    "tender-clause-extract": {1: "tender_package"},
    "gap-remediation-advisor": {2: "match_recalculate"},
    "deviation-table-draft": {2: "match_recalculate"},
    "outline-planner": {3: "outline_plan"},
    "section-draft-writer": {4: "chapter_draft"},
    "consistency-and-placeholder-scan": {4: "chapter_draft", 6: "review_scan"},
    "supervisor-review-brief": {6: "review_scan"},
}


@dataclass(frozen=True, repr=False)
class Entry:
    id: int
    request: UUID
    skill: str
    model: str
    status: str
    project: int
    segment: str
    engine: int
    revision: int
    stage: int
    document: int | None
    source: int | None
    redacted: bool

    def locate(self, stack: Stack) -> None:
        """按任务号和实际项目绑定核对用途，问答不得冒用任务或原件。"""
        coords = _SEGMENT.fullmatch(self.segment)
        assert coords and self.redacted and self.engine > 0
        revision, stage, job, lease, doc, _, _ = map(int, coords.groups())
        assert (revision, stage, doc) == (self.revision, self.stage, self.document or 0)
        assert bool(doc) == bool(self.source) == (self.skill == "tender-clause-extract")
        if self.skill == ASK:
            assert job == lease == doc == 0
            return
        assert job > 0 and lease > 0
        with stack.admin() as conn:
            conn.execute("set transaction read only")
            row = conn.execute(
                "select project_id,job_type from public.async_jobs where id=%s", (job,)
            ).fetchone()
            assert row == (self.project, _JOBS[self.skill][stage])


def entries(stack: Stack, group: Group) -> list[Entry]:
    """仅用当前临时组织的代号读取必要字段，不取业务正文和对象键。"""
    with stack.admin() as conn:
        conn.execute("set transaction read only")
        rows = conn.execute(
            """select id,request_id,skill_name,model_name,status,project_id,
            segment_ref,engine_version,input_revision,stage_no,doc_id,doc_revision,redacted
            from public.llm_outbound_logs where org_id=%s order by id""",
            (group.account.org_id,),
        )
        return [
            TypeAdapter(Entry).validate_python(dict(zip(Entry.__annotations__, row, strict=True)))
            for row in rows
        ]


_CONDITION = ("故障响应时间不超过2小时",)
_GOALS = ("培训服务方案", "设备巡检方案")
_QUESTIONS = ("上调后如何核对", "下调后如何核对", "核对哪些条款")


def _private(value: object, permit: tuple[str, ...] = ()) -> None:
    rendered = json.dumps(value, ensure_ascii=False)
    assert not any(fragment in rendered for fragment in _FORBID if fragment not in permit)


def _sentence(row: object, keys: set[str], permit: tuple[str, ...], limit: int = 512) -> None:
    assert isinstance(row, dict) and set(row) == keys | {"sentence"}
    text = row["sentence"]
    assert isinstance(text, str) and 0 < len(text.strip()) <= len(text) <= limit
    _private(text, permit)
    _private({k: v for k, v in row.items() if k != "sentence"})


def verify_fields(skill: str, data: Mapping[str, object]) -> None:
    """只在对应业务句中放行这次任务的要求、目标和问题，其他位置仍用整份禁止清单。"""
    assert set(data) - {"points"} == _SHAPES[skill]
    rest = dict(data)
    if skill == "tender-clause-extract":
        facts = rest.pop("facts")
        assert isinstance(facts, list) and 0 < len(facts) <= 128
        for row in facts:
            _sentence(row, {"ref", "cue", "topics"}, _CONDITION)
    if skill == ASK:
        _sentence(rest.pop("question"), {"topics", "intent"}, _QUESTIONS, 1000)
    if "points" in rest:
        points = rest.pop("points")
        assert (
            isinstance(points, list)
            and points
            and skill
            in {
                ASK,
                "outline-planner",
                "section-draft-writer",
                "gap-remediation-advisor",
                "deviation-table-draft",
            }
        )
        for point in points:
            assert isinstance(point, dict)
            keys = {"kind", "ref", "terms"} | ({"condition"} & point.keys())
            kind = point["kind"]
            assert kind in {"title", "evidence", "requirement", "parameter"}
            if kind == "title":
                assert skill in {"section-draft-writer", "outline-planner"}
            allow = {"title": _GOALS, "requirement": _CONDITION}.get(kind, ())
            _sentence(point, keys, allow)
    _private(rest)


def inspect(stack: Stack, group: Group, stub: Stub) -> Callable[[bytes], bool]:
    """替身只检查摘要结构，不保存请求体。校验失败一律拒绝并让场景失败。"""

    def examine(raw: bytes) -> bool:
        packet = json.loads(raw)
        envelope = json.loads(packet["messages"][1]["content"])
        skill = envelope["skill"]
        data = envelope["data"]
        verify_fields(skill, data)
        rows = entries(stack, group)
        current = rows[-1]
        assert len(rows) == 2 * stub.attempts - 1
        assert current.status == "started" and current.redacted
        assert (current.skill, current.model) == (skill, packet["model"])
        points = data.get("points", [])
        if skill == ASK:
            assert data["stage"] == current.stage
            assert data["question"]["topics"] and data["question"]["intent"]
            assert data["sources"] == ["s1", "s2", "s3"][: len(data["sources"])]
            assert data["sources"] == [p["ref"] for p in points]
            assert data["facts"][0].startswith("state:")
        return True

    return examine


def paired(stack: Stack, group: Group, stub: Stub) -> list[Entry]:
    """核对替身每次实收与数据库两笔账、公开台账和组织隔离。"""
    rows = entries(stack, group)
    assert len(rows) == 2 * len(stub.requests) == 2 * stub.authenticated
    assert len({r.request for r in rows}) == len(stub.requests)
    for a, b, pair in zip(rows[::2], rows[1::2], stub.requests, strict=True):
        assert a.status == "started" and b.status in {"failed", "rejected", "timeout", "succeeded"}
        assert (a.skill, a.model) == pair
        assert a.request == b.request and a.id < b.id
        assert (a.skill, a.model, a.engine, a.segment) == (b.skill, b.model, b.engine, b.segment)
        assert a.project == b.project and a.revision == b.revision and a.source == b.source
        a.locate(stack)
    query = {"kind": "outbound", "days": "30"}
    public = LEDGER.validate_json(group.peer.get(RECORDS, params=query).content)
    assert [(r.id, r.action, r.model, r.result) for r in public] == [
        (r.id, r.skill, r.model, r.status) for r in reversed(rows)
    ]
    assert group.other.get(RECORDS, params=query).json() == []
    audit = group.first.get(RECORDS, params={**query, "kind": "audit"})
    assert audit.status_code == 200 and not any(s in audit.text for s in _FORBID)
    assert all(r["model"] is None for r in audit.json())
    return rows
