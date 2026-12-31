# 管理本机试用实例的私有目录、单实例锁和服务端配置。
# 只读取三个文字配置，不执行脚本、不接收连接串，不记录任何配置值。
import atexit
import fcntl
import os
import re
import stat
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[2]
MODEL_KEYS = ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL")
MAX_BYTES = 16384
CONTROL = "running"
STOP = "stop"
CONFIG_ERROR = "模型配置不可用，请检查 .env 权限（600）和三个 DEEPSEEK 变量。"
PRIVATE_ERROR = "本机数据目录不安全，请检查属主、权限和符号链接。"


class LocalError(Exception):
    """只携带适合终端显示的固定提示。"""


class InUse(LocalError):
    """同一目录的应用或账号管理进程仍在运行。"""


def _owned(info: os.stat_result) -> bool:
    return info.st_uid == os.getuid() and info.st_mode & 0o077 == 0


def read_private(path: Path) -> str:
    """输入受保护文件路径，返回有界文本。拒绝链接、非当前用户和过宽权限。"""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not _owned(info):
            raise LocalError(PRIVATE_ERROR)
        content = stream.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES or b"\0" in content:
            raise LocalError(PRIVATE_ERROR)
        return content.decode("utf-8")


def publish(path: Path, content: str) -> None:
    """原子写入当前实例的私有状态。写入失败抛 OSError，不覆盖原文件。"""
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(content.encode())
        stream.flush()
        os.fsync(stream.fileno())
    Path(stream.name).replace(path)


def _parse(lines: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines.splitlines():
        name, _, value = line.partition("=")
        name = name.strip()
        if name not in MODEL_KEYS:
            continue
        if name in values:
            raise LocalError(CONFIG_ERROR)
        if len(value) >= 2 and value[0] in "\"'" and value.endswith(value[0]):
            value = value[1:-1]
        values[name] = value
    return values


def settings(path: Path, overrides: Mapping[str, str]) -> dict[str, str]:
    """读取服务端配置，显式环境值（包括空值）优先。无文件可离线，非法文件拒绝。"""
    entries = {key: overrides[key] for key in MODEL_KEYS if key in overrides}
    if len(entries) == len(MODEL_KEYS):
        return entries
    try:
        return _parse(read_private(path)) | entries
    except FileNotFoundError:
        return entries
    except (OSError, UnicodeError, LocalError):
        raise LocalError(CONFIG_ERROR) from None


def local_port() -> int:
    """返回非特权回环端口。输入无效时拒绝，不另找端口。"""
    port = os.environ.get("BID_LOCAL_PORT", "8000")
    if not re.fullmatch("[0-9]{4,5}", port) or not 1024 <= int(port) <= 65535:
        raise LocalError("请把 BID_LOCAL_PORT 设为 1024 到 65535 的整数。")
    return int(port)


def directory(*, create: bool) -> Path:
    """返回仓库外私有绝对目录。禁止用已有普通目录或隐式回退覆盖指定实例。"""
    default = Path.home() / ".local/share/smart-bidding-native/v1"
    path = Path(os.environ.get("BID_LOCAL_DIR", str(default)))
    if not path.is_absolute() or path.is_symlink() or path.resolve().is_relative_to(ROOT):
        raise LocalError(PRIVATE_ERROR)
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or not _owned(info):
        raise LocalError(PRIVATE_ERROR)
    return path.resolve(strict=True)


@contextmanager
def exclusive(folder: Path, *, process_lifetime: bool = False) -> Iterator[None]:
    """持有整个服务或维护周期的目录锁。已有持有者时抛 InUse，退出自动释放。"""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    retained = False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise InUse("本实例已运行或正在维护，请先停止服务并等待维护完成。") from None
        # 应用需等解释器退出、非守护线程结束后才可维护，避免重置后仍存活旧会话。
        if process_lifetime:
            atexit.register(os.close, fd)
            retained = True
        yield
    finally:
        if not retained:
            os.close(fd)
