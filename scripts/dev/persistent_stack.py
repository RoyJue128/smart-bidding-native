# 持久实例复用临时栈的镜像、权限和版本化迁移，只替换数据卷和生命周期。
# 只清理本目录精确标记的易失资源，任何退出路径都不删除卷或创建替代空库。
import hashlib
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scripts.dev.local_stack import Stack, _docker
from scripts.dev.persistent_state import LocalError, publish, read_private

STATE = "instance.json"
LABEL = "smart-bidding.local.owner"
VOLUMES = {"database": "/var/lib/postgresql", "storage": "/tmp/objects"}
DAMAGED = "本机实例标识或数据卷不完整，请检查 Docker 上下文及原始数据，不要重建。"


class _Instance(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    identifier: str = Field(pattern="^[0-9a-f]{32}$")
    password: str = Field(pattern="^[A-Za-z0-9_-]{43}$", repr=False)
    provisioned: bool = False


def _load(folder: Path, create: bool) -> _Instance:
    try:
        return _Instance.model_validate_json(read_private(folder / STATE))
    except FileNotFoundError:
        if not create or any(folder.iterdir()):
            raise LocalError(DAMAGED) from None
    except (ValidationError, UnicodeError):
        raise LocalError(DAMAGED) from None
    instance = _Instance(identifier=uuid4().hex, password=secrets.token_urlsafe(32))
    publish(folder / STATE, instance.model_dump_json())
    return instance


def _local() -> None:
    if not _docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").startswith(
        "unix:///"
    ):
        raise LocalError("请切换到使用本机套接字的 Docker。")


class PersistentStack(Stack):
    def __init__(self, folder: Path, *, create: bool = False) -> None:
        super().__init__()
        self._folder = folder
        self._instance = _load(folder, create)
        self.name = "bid-v1-" + self._instance.identifier
        # 复制目录后锁不再共享。路径绑定阻止副本停止原实例或挂载它的卷。
        owner = hashlib.sha256(f"{folder.resolve()}:{self.name}".encode()).hexdigest()
        self._label = f"{LABEL}={owner}"

    def _root_password(self) -> str:
        return self._instance.password

    def _options(self, alias: str) -> tuple[str, ...]:
        flags = ("--label", self._label)
        if alias not in VOLUMES:
            return flags
        mount = f"type=volume,src={self.name}-{alias},dst={VOLUMES[alias]}"
        return (*flags, "--mount", mount)

    def _ensure_volumes(self) -> None:
        names = {self.name + "-" + key for key in VOLUMES}
        if not self._instance.provisioned:
            for name in sorted(names):
                _docker("volume", "create", "--label", self._label, name)
        owned = _docker("volume", "ls", "-q", "--filter", "label=" + self._label)
        if names != set(owned.splitlines()):
            raise LocalError(DAMAGED)
        if not self._instance.provisioned:
            self._instance.provisioned = True
            publish(self._folder / STATE, self._instance.model_dump_json())

    def start(self) -> None:
        """持有目录锁时启动本机数据库和受限服务。卷失配或迁移失败拒绝运行。"""
        _local()
        self._ensure_volumes()
        self.close()
        _docker("network", "create", "--label", self._label, self.name)
        super().start()

    def close(self) -> None:
        """按本实例标签和容器 ID 有序停机，含上次异常中断的资源。失败可重试。"""
        _local()
        label = "label=" + self._label
        listing = _docker(
            "ps", "-a", "--no-trunc", "--filter", label, "--format", "{{.ID}} {{.Names}}"
        )
        containers = {name: key for key, name in (line.split() for line in listing.splitlines())}
        for alias in ("storage", "auth", "database"):
            if key := containers.get(self.name + "-" + alias):
                _docker("stop", "--time", "20", key)
                _docker("rm", key)
        for network in _docker("network", "ls", "--no-trunc", "-q", "--filter", label).splitlines():
            _docker("network", "rm", network)
        self._containers.clear()
        self._admin_url = self.database = self.auth = self.storage = ""


@contextmanager
def running(folder: Path, *, create: bool = False) -> Iterator[PersistentStack]:
    """在已持锁的目录提供私有服务，启动失败和正常退出均关闭本轮容器。"""
    _local()
    stack = PersistentStack(folder, create=create)
    try:
        stack.start()
        yield stack
    finally:
        stack.close()
