# 本机 Auth 管理与联调夹具。直接调用时只走停服维护，临时栈继续使用随机合成账号。
# 不接收外部连接串，不向命令行、日志或仓库写入凭据。
import secrets
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
from pydantic import BaseModel, ValidationError

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from apps.api.clients.auth import SupabaseAuth
from apps.api.domain.errors import BusinessError, Code
from apps.api.repositories.database import Postgres
from scripts.dev.local_stack import Stack

TIMEOUT_SECONDS = 5
BAN_DURATION = "876000h"
FIXTURE_BYTES = b"bid-workbench-synthetic"
BUCKET = "bid-private"
type Connection = psycopg.Connection[tuple[object, ...]]


@dataclass(frozen=True, repr=False)
class Account:
    uid: UUID
    org_id: int
    account: str
    password: str


class _AdminResult(BaseModel):
    id: UUID


def _service(stack: Stack) -> dict[str, str]:
    return {"Authorization": "Bearer " + stack.token("service_role")}


def _auth_user(stack: Stack, fields: dict[str, str | bool], uid: UUID | None = None) -> UUID:
    endpoint = stack.auth + "/admin/users"
    if uid is not None:
        endpoint += f"/{uid}"
    try:
        result = httpx.request(
            "POST" if uid is None else "PUT",
            endpoint,
            json=fields,
            headers=_service(stack),
            timeout=TIMEOUT_SECONDS,
            trust_env=False,
            follow_redirects=False,
        )
        result.raise_for_status()
        identifier = _AdminResult.model_validate_json(result.content).id
    except (httpx.HTTPError, ValidationError):
        raise BusinessError(Code.OFFLINE) from None
    if uid is not None and uid != identifier:
        raise BusinessError(Code.DENIED)
    return identifier


def _operator(stack: Stack, conn: Connection, admin: Account) -> None:
    identity = SupabaseAuth(stack.auth).authenticate(admin.account, admin.password)
    row = conn.execute(
        """select 1 from public.user_profiles where org_id=%s and id=%s
           and role='admin' and org_id=private.active_org(id) for update""",
        (admin.org_id, admin.uid),
    ).fetchone()
    if identity.uid != admin.uid or not row:
        raise BusinessError(Code.DENIED)


def _audit(conn: Connection, admin: Account, member: Account, action: str) -> None:
    conn.execute(
        """insert into public.audit_logs(org_id,actor_id,action,target_type,target_id,
           request_id,result) values (%s,%s,%s,'成员',%s,%s,'成功')""",
        (admin.org_id, admin.uid, action, str(member.uid), uuid4()),
    )


def _organization(conn: Connection, name: str = "合成测试组织") -> int:
    row = conn.execute(
        "insert into public.organizations(name) values (%s) returning id", (name,)
    ).fetchone()
    if not row or type(row[0]) is not int:
        raise BusinessError(Code.OFFLINE)
    return row[0]


def _enroll(
    conn: Connection,
    member: Account,
    administrator: Account | None,
    specialist_alias: str = "投标专员",
) -> None:
    role, alias = ("specialist", specialist_alias) if administrator else ("admin", "内部管理员")
    conn.execute(
        """insert into public.user_profiles(id,org_id,role,display_name_alias)
           values (%s,%s,%s,%s)""",
        (member.uid, member.org_id, role, alias),
    )
    _audit(conn, administrator or member, member, "创建账号")


def create_account(stack: Stack, *, administrator: Account | None = None) -> Account:
    """在临时栈创建新组织管理员或已有管理员的同组织成员，返回合成账号。无权限拒绝。"""
    account = uuid4().hex + "@example.com"
    password = secrets.token_urlsafe(32)
    with stack.admin() as conn:
        if administrator is None:
            org_id = _organization(conn)
        else:
            _operator(stack, conn, administrator)
            org_id = administrator.org_id
        # 先由 Auth 生成身份。若成员事务中断，此身份没有组织，所有业务访问仍拒绝。
        uid = _auth_user(stack, {"email": account, "password": password, "email_confirm": True})
        member = Account(uid, org_id, account, password)
        _enroll(conn, member, administrator)
        return member


def _authorize(stack: Stack, conn: Connection, admin: Account, member: Account) -> None:
    _operator(stack, conn, admin)
    row = conn.execute(
        """select 1 from public.user_profiles where org_id=%s and id=%s
           and org_id=private.active_org(id) for update""",
        (admin.org_id, member.uid),
    ).fetchone()
    if member.org_id != admin.org_id or not row:
        raise BusinessError(Code.DENIED)


def disable_account(stack: Stack, administrator: Account, member: Account) -> None:
    """经同组织管理员停用成员，无返回。Auth 暂不可用时保留本地撤销并报告失败。"""
    with stack.admin() as conn:
        _authorize(stack, conn, administrator, member)
        conn.execute(
            "update public.user_profiles set active=false where org_id=%s and id=%s",
            (administrator.org_id, member.uid),
        )
        _audit(conn, administrator, member, "停用成员")
    # 先提交成员撤销，避免远端超时或旧 JWT 继续通过权限检查。
    _auth_user(stack, {"ban_duration": BAN_DURATION}, member.uid)


def reset_account(stack: Stack, administrator: Account, member: Account) -> Account:
    """经同组织管理员重置有效成员口令，返回更新后的账号。禁止借重置恢复已停用账号。"""
    return _reset_password(stack, administrator, member, secrets.token_urlsafe(32))


def _reset_password(
    stack: Stack, administrator: Account, member: Account, password: str
) -> Account:
    with stack.admin() as conn:
        _authorize(stack, conn, administrator, member)
        _auth_user(stack, {"password": password}, member.uid)
        _audit(conn, administrator, member, "重置口令")
    return replace(member, password=password)


def _upload(stack: Stack, key: str) -> None:
    try:
        result = httpx.post(
            f"{stack.storage}/object/{BUCKET}/{key}",
            content=FIXTURE_BYTES,
            headers={**_service(stack), "Content-Type": "application/octet-stream"},
            trust_env=False,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
        )
        result.raise_for_status()
    except httpx.HTTPError:
        raise BusinessError(Code.OFFLINE) from None


def prepare_object(stack: Stack, member: Account, project: int | None = None) -> int:
    """为有效合成成员写一份固定测试对象，返回元数据 ID。越权拒绝，上传失败回滚。"""
    with Postgres(stack.database).begin(member.uid) as tx:
        if tx.actor.org != member.org_id:
            raise BusinessError(Code.DENIED)
        if project is not None:
            tx.project(project)
        key = f"orgs/{tx.actor.org}/{uuid4().hex}"
        row = tx.conn.execute(
            """insert into public.file_objects(org_id,project_id,object_key)
               values (%s,%s,%s) returning id""",
            (tx.actor.org, project, key),
        ).fetchone()
        if not row or type(row[0]) is not int:
            raise BusinessError(Code.OFFLINE)
        tx.log(uuid4(), "准备合成文件", f"文件/{row[0]}", "成功")
        _upload(stack, key)
        return row[0]


if __name__ == "__main__":
    from scripts.dev.persistent_accounts import main

    raise SystemExit(main(sys.argv[1:]))
