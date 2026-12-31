# 为本机联调和持久入口共用 PostgreSQL、Auth 和 Storage 启动顺序。默认仍是临时栈。
# 不连接宿主数据库，不挂载本地目录，不允许远程 Docker 或在线拉取镜像。
import os
import secrets
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import httpx
import jwt
import psycopg
from psycopg import sql

PG = "pgvector/pgvector@sha256:c29f30688a9ad961691bdf0ec1650717cc132a5814619d80f80463d6e4c42e47"
AUTH = "supabase/gotrue@sha256:6a916b47af0386b7e0152ca84f3d45d050bf056e449a75a5460b48742fd67822"
STORE = (
    "supabase/storage-api@sha256:018be0ff5342008ba8fa1db2f093c4554094d8915ab2b9d4a339f9d1e30dae19"
)
DB = Path(__file__).resolve().parents[2] / "db"
LOCAL = "http://127.0.0.1:"
WAIT_SECONDS = 40
SERVICE_SECONDS = 3600
AUTH_ROLE = "supabase_auth_admin"
STORE_ROLE = "supabase_storage_admin"
API_LOGIN = "workbench_login"
# auth.uid() 和 storage.objects 各归上游迁移所有，抢先创建会导致启动权限冲突。
BOOTSTRAP = """
create role anon nologin;
create role authenticated nologin;
create role service_role nologin bypassrls;
create role authenticator nologin;
grant anon,authenticated,service_role to authenticator;
create role workbench_login login noinherit nobypassrls;
create role supabase_auth_admin login;
create schema auth authorization supabase_auth_admin;
alter role supabase_auth_admin set search_path=auth,public;
create role supabase_storage_admin login;
create schema storage authorization supabase_storage_admin;
alter role supabase_storage_admin set search_path=storage,public;
grant anon,authenticated,service_role to supabase_storage_admin;
grant create on database postgres to supabase_storage_admin;
create extension if not exists vector;
"""
STORAGE_GRANTS = """
revoke create on database postgres from supabase_storage_admin;
grant usage on schema storage to service_role,authenticated,anon;
grant select,insert,update,delete on all tables in schema storage to service_role;
grant usage on all sequences in schema storage to service_role;
grant select on storage.objects,storage.buckets to authenticated,anon;
"""


def _docker(*args: str, params: dict[str, str] | None = None) -> str:
    env = {"HOME": str(Path.home()), "PATH": os.environ["PATH"], **(params or {})}
    try:
        result = subprocess.run(
            ["docker", *args], env=env, capture_output=True, text=True, timeout=90, check=True
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(f"本地容器操作失败，请检查镜像、迁移和运行环境（{args[0]}）。") from None
    return result.stdout.strip()


def _database_ready(url: str) -> psycopg.Connection[tuple[object, ...]]:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        try:
            return psycopg.connect(url, connect_timeout=2)
        except psycopg.OperationalError:
            time.sleep(0.5)
    raise RuntimeError("本地数据库未就绪，请检查容器运行状态。")


def _wait(url: str, name: str) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    with httpx.Client(timeout=2, trust_env=False) as client:
        while time.monotonic() < deadline:
            try:
                status = client.get(url).status_code
            except httpx.HTTPError:
                status = None
            if status == 200:
                return
            time.sleep(0.5)
    raise RuntimeError(f"{name} 未就绪，请检查本机镜像和服务配置。")


@dataclass(repr=False)
class Stack:
    name: str = field(default_factory=lambda: "bid-local-" + uuid4().hex[:12], init=False)
    _seed: str = field(default_factory=lambda: secrets.token_urlsafe(48), init=False)
    _admin_url: str = field(default="", init=False)
    _containers: list[str] = field(default_factory=list, init=False)
    database: str = field(default="", init=False)
    auth: str = field(default="", init=False)
    storage: str = field(default="", init=False)

    def token(self, role: str) -> str:
        """按角色返回本轮短时服务凭据。未知角色抛 ValueError。"""
        if role not in {"service_role", "anon"}:
            raise ValueError("无效角色")
        claims = {"role": role, "iss": "supabase", "exp": int(time.time()) + SERVICE_SECONDS}
        return jwt.encode(claims, self._seed, algorithm="HS256")

    def admin(self) -> psycopg.Connection[tuple[object, ...]]:
        """仅供初始化和断言使用。返回本轮管理连接，未启动或已回收时拒绝。"""
        if not self._admin_url:
            raise RuntimeError("请先启动临时数据库。")
        return psycopg.connect(self._admin_url, connect_timeout=5)

    def _options(self, alias: str) -> tuple[str, ...]:
        return ()

    def _run(self, image: str, alias: str, port: int, params: dict[str, str]) -> str:
        flags = [arg for key in params for arg in ("--env", key)]
        instance = _docker(
            "run",
            "--detach",
            "--pull=never",
            "--network",
            self.name,
            "--name",
            self.name + "-" + alias,
            "--network-alias",
            alias,
            "--publish",
            f"127.0.0.1::{port}",
            "--log-driver",
            "none",
            *self._options(alias),
            *flags,
            image,
            params=params,
        )
        self._containers.append(instance)
        address = _docker("port", instance, f"{port}/tcp")
        host, _, bound = address.rpartition(":")
        if host != "127.0.0.1" or not bound.isdecimal():
            raise RuntimeError("容器未绑定至单个回环地址，请检查 Docker 网络。")
        return bound

    def _root_password(self) -> str:
        return secrets.token_urlsafe(32)

    def _database(self) -> dict[str, str]:
        root = self._root_password()
        port = self._run(PG, "database", 5432, {"POSTGRES_PASSWORD": root})
        local = f"127.0.0.1:{port}/postgres"
        self._admin_url = f"postgresql://postgres:{root}@{local}"
        roles = {role: secrets.token_urlsafe(32) for role in (API_LOGIN, AUTH_ROLE, STORE_ROLE)}
        with _database_ready(self._admin_url) as conn:
            # 上游迁移在此事务之后才启动，重入时只轮换当次服务密码。
            if not conn.execute("select 1 from pg_roles where rolname=%s", (API_LOGIN,)).fetchone():
                conn.execute(BOOTSTRAP)
            for role, password in roles.items():
                conn.execute(
                    sql.SQL("alter role {} password {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
        self.database = f"postgresql://{API_LOGIN}:{roles.pop(API_LOGIN)}@{local}"
        return {
            role: f"postgresql://{role}:{password}@database:5432/postgres?sslmode=disable"
            for role, password in roles.items()
        }

    def _services(self, urls: dict[str, str]) -> None:
        auth = {
            "GOTRUE_API_HOST": "0.0.0.0",
            "GOTRUE_API_PORT": "9999",
            "API_EXTERNAL_URL": LOCAL + "8000",
            "GOTRUE_SITE_URL": LOCAL + "8000",
            "GOTRUE_DB_DRIVER": "postgres",
            "GOTRUE_DB_DATABASE_URL": urls[AUTH_ROLE],
            "GOTRUE_JWT_SECRET": self._seed,
            "GOTRUE_DISABLE_SIGNUP": "true",
            "GOTRUE_EXTERNAL_EMAIL_ENABLED": "true",
            "GOTRUE_MAILER_AUTOCONFIRM": "true",
            "GOTRUE_JWT_AUD": "authenticated",
            "GOTRUE_JWT_ADMIN_ROLES": "service_role",
            "GOTRUE_JWT_DEFAULT_GROUP_NAME": "authenticated",
        }
        self.auth = LOCAL + self._run(AUTH, "auth", 9999, auth)
        _wait(self.auth + "/health", "Auth")
        storage = {
            "ANON_KEY": self.token("anon"),
            "SERVICE_KEY": self.token("service_role"),
            "POSTGREST_URL": "http://127.0.0.1:3000",
            "PGRST_JWT_SECRET": self._seed,
            "DATABASE_URL": urls[STORE_ROLE],
            "STORAGE_BACKEND": "file",
            "FILE_STORAGE_BACKEND_PATH": "/tmp/objects",
            "TENANT_ID": "local",
            "REGION": "local",
            "GLOBAL_S3_BUCKET": "local",
            "FILE_SIZE_LIMIT": "104857600",
            "DB_INSTALL_ROLES": "false",
        }
        self.storage = LOCAL + self._run(STORE, "storage", 5000, storage)
        _wait(self.storage + "/status", "Storage")

    def migrate(self) -> None:
        """在本轮数据库执行仓库的 psql 迁移。可重放，失败抛 RuntimeError。"""
        instance = self._containers[0]
        _docker("exec", instance, "mkdir", "-p", "/tmp/bid")
        for folder in ("schema", "migrations"):
            _docker("cp", str(DB / folder), f"{instance}:/tmp/bid/")
        for migration in sorted((DB / "migrations").glob("*.sql")):
            _docker(
                "exec",
                instance,
                "psql",
                "-X",
                "-U",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                "-f",
                f"/tmp/bid/migrations/{migration.name}",
            )

    def start(self) -> None:
        """初始化三个服务和应用角色。失败抛异常，由 isolated 负责清理。"""
        self._services(self._database())
        with self.admin() as conn:
            conn.execute(STORAGE_GRANTS)
        self.migrate()
        with self.admin() as conn:
            conn.execute("grant workbench_api to workbench_login")

    def close(self) -> None:
        """销毁本轮专属容器、匿名卷和网络。回收不完整时抛异常。"""
        self._admin_url = self.database = self.auth = self.storage = ""
        failures = []
        for instance in reversed(self._containers):
            try:
                _docker("rm", "--force", "--volumes", instance)
            except RuntimeError:
                failures.append(instance)
        _docker("network", "rm", self.name)
        if failures:
            raise RuntimeError("临时容器回收不完整，请核对本轮服务。")


@contextmanager
def isolated() -> Iterator[Stack]:
    """提供仅限本机的临时环境。上游或业务迁移失败时清理资源并报错。"""
    if not _docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith(
        "unix://"
    ):
        raise RuntimeError("请使用本机 Docker。")
    stack = Stack()
    _docker("network", "create", stack.name)
    try:
        stack.start()
        yield stack
    finally:
        stack.close()
