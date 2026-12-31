"""用真实工作台路由和进程内合成身份核对助手的授权、回执与外发顺序。
只替换事务和模型，模拟每次事务退出、发送及并发修改，绝不发送网络请求。
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Protocol, cast
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from apps.api.domain.clauses import scan
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import ASK, Gate, Online, QuestionContext, Skills
from apps.api.domain.operations import FileObjects, JobOwners, ModelWriter, Outbound
from apps.api.domain.records import Database, Identity, Project, Settings
from apps.api.domain.tenders import Document, Line, Package, Tender, Tenders
from apps.api.domain.workflow import Stage
from apps.api.main import create_workbench
from apps.api.services.sessions import Sessions
from tests.m1.fixtures import ACTOR, ORIGIN, login

PATH = "/api/projects/1/assistant-messages"
MODE = "/api/settings/offline-modes"
FORM = {"revision": 7, "stage": 1, "message": "哪些要求需要核实？"}
PROJECT = Project(1, "合成", 7, "drafting", 1, None, (Stage.ACTIVE, *(Stage.LOCKED,) * 5))
LINE = Line("19", "资格要求", "章一", "", 2, (0.1, 0.1, 0.5, 0.5), package="1", confidence="1")
DOC = Document(2, 4, 1, "primary_tender", "application/pdf", "0" * 64, 2)
STATE = Tender(
    1,
    7,
    "ready",
    (DOC,),
    packages=(Package("1", "合成包"),),
    package="1",
    clauses=scan(2, (LINE,), ()),
)


class Unit(Tenders, Outbound, FileObjects, ModelWriter, JobOwners, Protocol):
    pass


class Adapter:
    def __init__(self, tx: MagicMock) -> None:
        self.tx = tx
        self.hook = MagicMock()
        self.response = "请对照原文核对资格条件。"
        self.sent = 0
        self.locked = False
        self.committed: list[tuple[object, ...]] = []

    model = "deepseek-flash"

    def bind(self, gate: Gate, model: str | None = None) -> Skills:
        """绑定一次性回调，返回本轮合成客户端。"""
        assert model == self.model
        self.gate = gate
        return cast(Skills, self)

    def ask(self, question: str, context: QuestionContext) -> str:
        """按固定问题和脱敏统计核对回调，返回合成答案。"""
        assert context == QuestionContext(
            1, ("state:in_progress", "clauses:1", "confirmed:0", "critical:0"), ("s1",)
        )
        rid = self.gate.before(ASK)
        assert not self.locked
        assert self.committed[-1] == (rid, 1, ASK, "v7:s1:j0:l0:d0:p1:b1", "started", self.model)
        self.sent += 1
        self.hook()
        self.gate.finish(rid, "succeeded")
        return self.response

    @contextmanager
    def begin(self, uid: UUID) -> Iterator[MagicMock]:
        """拒绝嵌套事务，仅正常退出时提交本次台账。"""
        assert uid == ACTOR.uid and not self.locked
        self.locked = True
        count = self.tx.outbound.call_count
        try:
            yield self.tx
            self.committed.extend(c.args for c in self.tx.outbound.call_args_list[count:])
        finally:
            self.locked = False


@contextmanager
def client(
    *, configured: bool = True, online: Online | None = None, default: str = "deepseek-flash"
) -> Iterator[tuple[TestClient, Adapter]]:
    """装配单组织受控端口及随机会话。"""
    tx = MagicMock(spec_set=Unit)
    tx.actor = ACTOR
    tx.settings.return_value = Settings(1, False)
    tx.before.return_value = None
    tx.project.return_value = PROJECT
    tx.tender.return_value = STATE
    tx.file_object.return_value = (1, "orgs/1/" + "a" * 32, 1)
    db = MagicMock(spec_set=Database)
    api = Adapter(tx)
    db.begin.side_effect = api.begin
    auth = MagicMock()
    auth.authenticate.return_value = Identity(ACTOR.uid, 600)
    app = create_workbench(
        origin=ORIGIN, online=(online or api) if configured else None, default_model=default
    )
    app.state.database = db
    app.state.sessions = Sessions(db, auth)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as c:
        assert login(c).status_code == 200
        yield c, api


def test_online_answer_bound_to_request_and_original_scope() -> None:
    with client() as (c, api):
        request = str(uuid4())
        body = dict(FORM, requestId=request)
        assert c.get(MODE).json() == {"revision": 1, "offline": False, "connected": True}
        result = c.post(PATH, json=body)
        assert result.status_code == 200
        assert result.json() == {
            "id": 1,
            "revision": 7,
            "stage": 1,
            "mode": "online",
            "label": "AI 建议，请以原文和规则校验为准",
            "answer": api.response,
            "sources": [{"ref": "s1", "anchorId": "d2-19", "page": 2, "table": "qualification"}],
        }
        assert len(api.committed) == 2 and api.committed[0][0] != UUID(request)
        assert api.committed[1] == (*api.committed[0][:-2], "succeeded", api.model)
        api.tx.before.return_value = {"id": 1}
        assert c.post(PATH, json=body).status_code == 409
        assert api.sent == 1
        for method in (api.tx.log, api.tx.outbound, api.tx.receipt):
            assert str(FORM["message"]) not in repr(method.call_args_list)
            assert api.response not in repr(method.call_args_list)


@pytest.mark.parametrize("configured", [False, True])
def test_offline_never_sends(configured: bool) -> None:
    with client(configured=configured) as (c, api):
        api.tx.settings.return_value = Settings(2, configured)
        assert c.get(MODE).json()["connected"] is False
        result = c.post(PATH, json=dict(FORM, requestId=str(uuid4())))
        assert result.status_code == 200 and result.json()["mode"] == "offline"
        assert result.json()["sources"] == []
        assert api.sent == 0 and api.committed == []


@pytest.mark.parametrize(
    ("field", "value", "status"),
    [
        ("stage", 2, 409),
        ("revision", 6, 409),
        ("sources", [], 422),
        ("stage", True, 422),
        ("message", " ", 422),
        ("message", "文" * 1001, 422),
        ("org", 2, 422),
    ],
)
def test_refuse_untrusted_request(field: str, value: object, status: int) -> None:
    with client() as (c, api):
        body = {**FORM, field: value, "requestId": str(uuid4())}
        assert c.post(PATH, json=body).status_code == status
        assert api.sent == 0 and api.committed == []


@pytest.mark.parametrize("fault", ["version", "switch", "logout", "package"])
def test_close_real_call_before_refusing_stale_adoption(fault: str) -> None:
    with client() as (c, api):

        def change() -> None:
            if fault == "switch":
                api.tx.settings.return_value = Settings(2, True)
            elif fault == "version":
                api.tx.project.return_value = replace(PROJECT, revision=8)
            elif fault == "package":
                api.tx.tender.return_value = replace(STATE, package="2")
            else:
                assert (
                    c.delete(
                        "/api/sessions/" + c.get("/api/sessions/current").json()["id"]
                    ).status_code
                    == 204
                )

        api.hook.side_effect = change
        result = c.post(PATH, json=dict(FORM, requestId=str(uuid4())))
        assert result.status_code in (401, 403, 409, 503)
        assert "answer" not in result.json()
        assert [row[-2] for row in api.committed] == ["started", "succeeded"]


@pytest.mark.parametrize(("fail_at", "sent"), [("started", 0), ("succeeded", 1)])
def test_no_adoption_on_ledger_failure(fail_at: str, sent: int) -> None:
    with client() as (c, api):

        def record(*args: object) -> None:
            if args[-2] == fail_at:
                raise BusinessError(Code.OFFLINE)

        api.tx.outbound.side_effect = record
        result = c.post(PATH, json=dict(FORM, requestId=str(uuid4())))
        assert result.status_code == 503 and "answer" not in result.json()
        assert api.sent == sent and len(api.committed) == sent
