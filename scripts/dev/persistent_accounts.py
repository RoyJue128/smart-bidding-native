# 仅在本机应用已退出时，以终端交互完成首次建号及同组织成员维护。
# 不提供 HTTP 管理入口、口令参数或登录旁路。角色与别名由服务端确定。
import getpass
import os
import re
import sys
import warnings
from dataclasses import dataclass
from uuid import UUID

from apps.api.clients.auth import SupabaseAuth
from scripts.dev.init_account import (
    Account,
    Connection,
    _auth_user,
    _enroll,
    _operator,
    _organization,
    _reset_password,
    disable_account,
)
from scripts.dev.local_stack import Stack
from scripts.dev.persistent_stack import running
from scripts.dev.persistent_state import MODEL_KEYS, LocalError, directory, exclusive

MIN_LENGTH = 12
MAX_BYTES = 72
DENIED = "账号不可用，请核对管理员身份、密码及同组织成员状态。"
USAGE = "首次建管理员请勿加参数。另支持 --add、--reset、--disable。"


@dataclass(repr=False, frozen=True)
class Request:
    action: str
    target: str
    password: str
    operator: str = ""
    current: str = ""


def _email(prompt: str) -> str:
    value = getpass.getpass(prompt).strip().lower()
    if len(value) > 254 or not re.fullmatch(r"[a-z0-9._+-]+@[a-z0-9.-]+\.[a-z]{2,}", value):
        raise LocalError("账号格式不正确，请使用内部邮箱地址。")
    return value


def _password() -> str:
    password = getpass.getpass("新密码（至少 12 个字符，最多 72 字节）：")
    if len(password.strip()) < MIN_LENGTH or len(password.encode()) > MAX_BYTES:
        raise LocalError("密码长度不符，请重新设置。")
    if password != getpass.getpass("再次输入新密码："):
        raise LocalError("两次输入的密码不同，请重新设置。")
    return password


def _prompt(action: str) -> Request:
    if not sys.stdin.isatty():
        raise LocalError("请在交互终端运行，账号与密码不会回显。")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        if action == "init":
            return Request(action, _email("首位管理员邮箱："), _password())
        operator = _email("管理员邮箱：")
        current = getpass.getpass("当前管理员密码：")
        target = _email("目标账号邮箱：")
        if action == "--disable":
            if operator == target or getpass.getpass("确认停用专员请输入 YES：") != "YES":
                raise LocalError("已取消停用。管理员不能停用自己。")
            return Request(action, target, "", operator, current)
        return Request(action, target, _password(), operator, current)


def _lookup(conn: Connection, email: str, password: str, org: int | None = None) -> Account:
    row = conn.execute(
        """select p.id,p.org_id from public.user_profiles p join auth.users u on p.id=u.id
           where lower(u.email)=%s and p.org_id=private.active_org(p.id)
           and (p.org_id=%s or (%s::bigint is null and p.role='admin'))""",
        (email, org, org),
    ).fetchone()
    if not row or not isinstance(row[0], UUID) or type(row[1]) is not int:
        raise LocalError(DENIED)
    return Account(row[0], row[1], email, password)


def _identity(stack: Stack, conn: Connection, request: Request) -> UUID:
    row = conn.execute(
        """select u.id,p.id from auth.users u left join public.user_profiles p on u.id=p.id
           where lower(u.email)=%s""",
        (request.target,),
    ).fetchone()
    if not row:
        return _auth_user(
            stack, {"email": request.target, "password": request.password, "email_confirm": True}
        )
    # 上次 Auth 已创建而成员事务中断时，必须再次证明口令且身份尚未归属任何组织。
    if row[1] is not None:
        raise LocalError("账号已存在。如需修改密码请使用 --reset。")
    uid = SupabaseAuth(stack.auth).authenticate(request.target, request.password).uid
    if uid != row[0]:
        raise LocalError(DENIED)
    return uid


def _create(stack: Stack, conn: Connection, request: Request, admin: Account | None) -> None:
    alias = "内部管理员"
    if admin is None:
        if conn.execute("select 1 from public.organizations limit 1").fetchone():
            raise LocalError("已完成初始化。新增专员请使用 --add。")
        org = _organization(conn, "内部投标团队")
    else:
        _operator(stack, conn, admin)
        org = admin.org_id
        # 水印和审计需要区分同组织的同事，不使用邮箱，也不复用已停用成员的别名。
        row = conn.execute(
            "select count(*) from public.user_profiles where org_id=%s and role='specialist'",
            (org,),
        ).fetchone()
        if not row or type(row[0]) is not int:
            raise LocalError(DENIED)
        alias = f"投标专员 {row[0] + 1}"
    uid = _identity(stack, conn, request)
    _enroll(conn, Account(uid, org, request.target, request.password), admin, alias)


def maintain(stack: Stack, request: Request) -> None:
    """输入已独占的本机栈及终端请求，成功无返回。无权限、身份冲突或上游失败拒绝。"""
    with stack.admin() as conn:
        if request.action == "init":
            return _create(stack, conn, request, None)
        admin = _lookup(conn, request.operator, request.current)
        if request.action == "--add":
            return _create(stack, conn, request, admin)
        member = _lookup(conn, request.target, "", admin.org_id)
    if request.action == "--disable" and admin.uid != member.uid:
        disable_account(stack, admin, member)
    elif request.action == "--reset":
        _reset_password(stack, admin, member, request.password)
    else:
        raise LocalError(DENIED)


def main(arguments: list[str]) -> int:
    """解析本机维护命令，先独占再读口令。失败返回非零，不显示原始异常。"""
    os.umask(0o077)
    for key in MODEL_KEYS:
        os.environ.pop(key, None)
    try:
        if arguments not in ([], ["--add"], ["--reset"], ["--disable"]):
            raise LocalError(USAGE)
        action = arguments[0] if arguments else "init"
        folder = directory(create=action == "init")
        with exclusive(folder):
            request = _prompt(action)
            print("正在准备本机账号服务，操作结束后会自动停机。", flush=True)
            with running(folder, create=action == "init") as stack:
                maintain(stack, request)
    except LocalError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
        print("输入已中止，请在安全的交互终端重试。", file=sys.stderr)
        return 1
    except Exception:
        print("未能确认操作完成，请核对本机服务、数据目录和管理员凭据。", file=sys.stderr)
        return 1
    print("账号操作成功。可继续维护，或运行 scripts/dev/start-local.sh。")
    return 0
