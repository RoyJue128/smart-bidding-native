"""通过真实回环 HTTP 检查两组织、幂等、审计、取消和重启续接。
仅向服务层提交待执行任务来固定时序，不写任务状态、不替换执行器。
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic, sleep
from uuid import UUID, uuid4

import httpx
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.operations import owner
from apps.api.domain.records import Database, Job, Project, Receipt, Record
from apps.api.services import projects

PROJECTS = "/api/projects"
JOBS = "/api/jobs"
RECORDS = "/api/settings/records"
MODE = "/api/settings/offline-modes"
CURRENT = "/api/sessions/current"
RESULT_WAIT = 15
JOB = TypeAdapter(Job)
PROJECT = TypeAdapter(Project)
RECEIPT: TypeAdapter[Receipt] = TypeAdapter(Receipt)
LEDGER = TypeAdapter(list[Record])


@dataclass(frozen=True, repr=False)
class Member:
    """仅在本轮进程内保存临时身份，禁止打印。"""

    uid: UUID
    account: str
    password: str
    alias: str


@contextmanager
def signed_in(origin: str, member: Member) -> Iterator[httpx.Client]:
    """按本轮回环地址登录，返回独立客户端。上游认证或会话不符立即失败。"""
    url = httpx.URL(origin)
    assert url.scheme == "http" and url.host == "127.0.0.1" and url.port
    with httpx.Client(
        base_url=origin,
        headers={"Origin": origin},
        trust_env=False,
        follow_redirects=False,
        timeout=10,
    ) as client:
        reply = client.post("/login", json={"account": member.account, "password": member.password})
        assert reply.status_code == 200 and reply.json()["alias"] == member.alias
        assert client.get(CURRENT).json() == reply.json()
        yield client


def _denied(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"code", "message", "detail"} and body["code"] == code
    assert body["detail"] == {} and body["message"]


def _record(client: httpx.Client, action: str, alias: str, result: str) -> list[Record]:
    response = client.get(RECORDS)
    assert response.status_code == 200
    records = LEDGER.validate_json(response.content)
    return [r for r in records if (r.action, r.alias, r.result) == (action, alias, result)]


def _job(client: httpx.Client, identifier: int, status: str) -> Job:
    deadline = monotonic() + RESULT_WAIT
    while monotonic() < deadline:
        response = client.get(f"{JOBS}/{identifier}")
        assert response.status_code == 200
        job = JOB.validate_json(response.content)
        assert job.id == identifier
        if job.status == status:
            return job
        sleep(0.15)
    raise AssertionError("任务未按期到达预期状态")


def _auto_complete(client: httpx.Client, project: int) -> None:
    # 任务 GET 会通知原队列。先只读审计，证实建项自身触发了初始化。
    deadline = monotonic() + RESULT_WAIT
    while monotonic() < deadline:
        response = client.get(RECORDS)
        assert response.status_code == 200
        records = LEDGER.validate_json(response.content)
        actual = [
            r.result for r in records if r.target == f"项目 {project}" and r.action == "初始化项目"
        ]
        if actual:
            assert actual == ["成功"]
            return
        sleep(0.15)
    raise AssertionError("建项后未自动完成初始化")


def _create(client: httpx.Client, key: UUID, title: str) -> Receipt:
    payload = {"requestId": str(key), "title": title}
    first = client.post(PROJECTS, json=payload)
    assert first.status_code == 202
    receipt = RECEIPT.validate_json(first.content, strict=True)
    _auto_complete(client, receipt["id"])
    repeat = client.post(PROJECTS, json=payload)
    assert repeat.status_code == 202 and repeat.json() == receipt
    conflict = client.post(PROJECTS, json={**payload, "title": title + "变更"})
    _denied(conflict, 409, "REQUEST_CONFLICT")
    job = _job(client, receipt["job"], "succeeded")
    assert job.project == receipt["id"] and job.progress == 100
    return receipt


def organizations(first: httpx.Client, peer: httpx.Client, other: httpx.Client) -> int:
    """同组织两人复用同一请求号，分别生成一份结果。第三人跨组织读写必须失败。"""
    key = uuid4()
    one = _create(first, key, "甲组第一次验收")
    two = _create(peer, key, "甲组第二次验收")
    assert one["id"] != two["id"] and one["job"] != two["job"]
    for client in (first, peer):
        listing = client.get(PROJECTS, params={"keyword": "甲组", "status": "drafting"})
        assert listing.status_code == 200
        assert sorted(row["id"] for row in listing.json()) == sorted([one["id"], two["id"]])
        for item in (one, two):
            project = PROJECT.validate_json(client.get(f"{PROJECTS}/{item['id']}").content)
            assert project.id == item["id"] and project.states == ("locked",) * 6
            assert _job(client, item["job"], "succeeded").project == project.id
    for path in (PROJECTS, JOBS):
        response = other.get(path)
        assert response.status_code == 200 and response.json() == []
    for path in (f"{PROJECTS}/{one['id']}", f"/projects/{one['id']}", f"{JOBS}/{one['job']}"):
        _denied(other.get(path), 403, "FORBIDDEN")
    cancel = other.post(
        f"{JOBS}/{one['job']}/cancellations", json={"requestId": str(uuid4()), "revision": 1}
    )
    _denied(cancel, 403, "FORBIDDEN")
    return one["id"]


def audit(client: httpx.Client, other: httpx.Client, alias: str, identifier: int) -> None:
    """检查助手越级拦截与离线偏好各写一次审计，不产生模型外发。"""
    current = client.get(MODE)
    assert current.status_code == 200 and current.json()["connected"] is False
    revision = current.json()["revision"]
    payload = {"requestId": str(uuid4()), "revision": revision, "offline": True}
    for _ in range(2):
        result = client.put(MODE, json=payload)
        assert result.status_code == 200 and result.json() == {"revision": revision + 1}
    assert client.get(MODE).json()["offline"] is True
    assert len(_record(client, "切换离线模式", alias, "成功")) == 1
    project = f"{PROJECTS}/{identifier}"
    for number in range(1, 7):
        path = f"{project}/stages/{number}"
        _denied(client.get(path), 409, "STAGE_CONFLICT")
        _denied(client.get(path.removeprefix("/api")), 409, "STAGE_CONFLICT")
        form = {"requestId": str(uuid4()), "revision": 1, "stage": number, "skill": "direct-export"}
        _denied(client.post(project + "/assistant-requests", json=form), 409, "STAGE_CONFLICT")
    assert len(_record(client, "请求助手", alias, "已拒绝")) == 6
    assert not _record(other, "请求助手", alias, "已拒绝")
    records = client.get(RECORDS)
    assert records.status_code == 200
    assert "direct-export" not in records.text and "甲组" not in records.text
    outbound = client.get(RECORDS, params={"kind": "outbound"})
    assert outbound.status_code == 200 and outbound.json() == []


def queued(db: Database, member: Member, title: str) -> Receipt:
    """走正式建项事务保留队列记录，调用方在首次查询前取消或停用。"""
    with db.begin(member.uid) as tx:
        actor = tx.actor
    return projects.create(db, actor, uuid4(), title, None)


def cancel(client: httpx.Client, receipt: Receipt) -> Job:
    """直接取消未被唤醒的任务，重复提交不得二次更新。"""
    identifier = receipt["job"]
    form = {"requestId": str(uuid4()), "revision": 1}
    url = f"{JOBS}/{identifier}/cancellations"
    first = client.post(url, json=form)
    assert first.status_code == 200
    repeated = client.post(url, json=form)
    assert repeated.status_code == 200 and repeated.json() == first.json()
    cancelled = _job(client, identifier, "cancelled")
    assert cancelled.revision == first.json()["revision"]
    return cancelled


def retry(client: httpx.Client, cancelled: Job, alias: str) -> None:
    """检查旧版拒绝和有效重试，轮询与重复提交后恰有一份成功结果。"""
    count = len(_record(client, "初始化项目", alias, "成功"))
    url = f"{JOBS}/{cancelled.id}/retries"
    stale = {"requestId": str(uuid4()), "revision": cancelled.revision - 1}
    _denied(client.post(url, json=stale), 409, "STALE_VERSION")
    form = {"requestId": str(uuid4()), "revision": cancelled.revision}
    first = client.post(url, json=form)
    assert first.status_code == 202
    repeated = client.post(url, json=form)
    assert repeated.status_code == 202 and first.json() == repeated.json()
    for _ in range(2):
        job = _job(client, cancelled.id, "succeeded")
        assert job.progress == 100 and job.project == cancelled.project
    assert len(_record(client, "初始化项目", alias, "成功")) == count + 1
    for action in ("取消任务", "重试任务"):
        assert len(_record(client, action, alias, "成功")) == 1


def revoked(client: httpx.Client) -> None:
    """停用后沿用原 HTTP 客户端检查旧会话，失效前不得刷新任务。"""
    for path in (CURRENT, PROJECTS, JOBS):
        _denied(client.get(path), 401, "UNAUTHENTICATED")


def resumed(
    client: httpx.Client, db: Database, member: Member, blocked: Receipt, valid: Receipt
) -> None:
    """进程重启后由同组有效成员刷新，核实停用任务无发布，正常任务恰好发布一次。"""
    for _ in range(2):
        assert client.get(JOBS).status_code == 200
        assert _job(client, valid["job"], "succeeded").project == valid["id"]
    with db.begin(member.uid) as tx:
        pending = tx.job(blocked["job"])
        assert pending.status == "queued" and pending.revision == 1 and pending.progress == 0
        try:
            owner(tx, pending.id)
        except BusinessError as error:
            assert error.code == Code.DENIED
        else:
            raise AssertionError("停用的任务发起人仍然有效")
        assert tx.records(True, 30) == []
        records = tx.records(False, 30)
    successes = [
        row.target.split()[-1]
        for row in records
        if row.action == "初始化项目" and row.result == "成功"
    ]
    assert str(blocked["id"]) not in successes
    assert successes.count(str(valid["id"])) == 1


def after_browser(db: Database, member: Member, original: Job) -> None:
    """核对浏览器操作留下的任务和独立审计，缺失、重复或离线外发均失败。"""
    with db.begin(member.uid) as tx:
        created = tx.projects("界面验收项目", "all")
        assert len(created) == 1 and created[0].title == "界面验收项目"
        current = tx.job(original.id)
        assert current.status == "succeeded" and current.progress == 100
        assert current.project == original.project and current.revision > original.revision
        records = tx.records(False, 30)
        assert not tx.records(True, 30)
    operations = [
        (r.action, r.target) for r in records if r.result == "成功" and r.alias == member.alias
    ]
    for action in ("取消任务", "重试任务"):
        assert operations.count((action, f"任务 {original.id}")) == 1
    assert operations.count(("初始化项目", f"项目 {original.project}")) == 1
    assert operations.count(("初始化项目", f"项目 {created[0].id}")) == 1
