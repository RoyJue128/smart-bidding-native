"""只读采样本轮 macOS Node 子进程及其唯一浏览器子树，不枚举系统进程。
RSS 是单帧驻留字节之和，共享页可能重复计数。仅供客户端独立报告。
"""

import ctypes
import os
import sys
from dataclasses import dataclass
from functools import cache
from threading import Lock
from typing import Protocol

_MAX_PROCESSES = 512
_MAX_PID = 2**31 - 1
_NS_PER_MS = 1_000_000
_PROC_PPID_ONLY = 6
_RUSAGE_INFO_V0 = 0
_ERROR = "客户端进程身份或读数不完整，本轮容量未验证。"


def _require(ok: bool) -> None:
    if not ok:
        raise RuntimeError(_ERROR)


@dataclass(frozen=True)
class Reading:
    """进程出生时标、驻留字节和自身累计 CPU 纳秒，不含子进程 CPU。"""

    start: int
    rss: int
    cpu_ns: int


class _Reader(Protocol):
    def children(self, pid: int) -> tuple[int, ...]: ...
    def read(self, pid: int) -> Reading: ...


class _Usage(ctypes.Structure):
    # Darwin sys/resource.h 的 rusage_info_v0，仅使用时标、CPU 与 RSS。
    _fields_ = [
        ("_uuid", ctypes.c_uint8 * 16),
        ("user", ctypes.c_uint64),
        ("system", ctypes.c_uint64),
        ("_unused", ctypes.c_uint64 * 4),
        ("rss", ctypes.c_uint64),
        ("_footprint", ctypes.c_uint64),
        ("start", ctypes.c_uint64),
        ("exit", ctypes.c_uint64),
    ]


class _Darwin:
    def __init__(self) -> None:
        _require(sys.platform == "darwin")
        lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        self._usage = lib.proc_pid_rusage
        self._usage.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.POINTER(_Usage))
        self._usage.restype = ctypes.c_int
        self._list = lib.proc_listpids
        self._list.argtypes = (ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int)
        self._list.restype = ctypes.c_int
        timebase = ctypes.CDLL("/usr/lib/libSystem.B.dylib").mach_timebase_info
        timebase.argtypes = (ctypes.POINTER(ctypes.c_uint32),)
        timebase.restype = ctypes.c_int
        scale = (ctypes.c_uint32 * 2)()
        _require(timebase(scale) == 0 and all(scale))
        self._numerator, self._denominator = scale

    def children(self, pid: int) -> tuple[int, ...]:
        """只取指定父进程的直接子 PID。失败或可能截断时抛错。"""
        buffer = (ctypes.c_int * (_MAX_PROCESSES + 1))()
        size = ctypes.sizeof(buffer)
        ctypes.set_errno(0)
        used = self._list(_PROC_PPID_ONLY, pid, buffer, size)
        _require(ctypes.get_errno() == 0 and 0 <= used < size)
        count, remainder = divmod(used, ctypes.sizeof(ctypes.c_int))
        _require(remainder == 0)
        return tuple(buffer[:count])

    def read(self, pid: int) -> Reading:
        """返回指定进程自身读数。进程退出或不可读时抛错。"""
        value = _Usage()
        _require(self._usage(pid, _RUSAGE_INFO_V0, ctypes.byref(value)) == 0)
        _require(value.exit == 0)
        cpu_ns = (value.user + value.system) * self._numerator // self._denominator
        return Reading(value.start, value.rss, cpu_ns)


def _positive(value: int) -> bool:
    return type(value) is int and value > 0


def _checked(item: Reading) -> Reading:
    _require(_positive(item.start) and _positive(item.rss))
    _require(type(item.cpu_ns) is int and item.cpu_ns >= 0)
    return item


@dataclass(frozen=True)
class _Frame:
    driver: Reading
    browser_pid: int
    owners: dict[int, int]
    readings: dict[int, Reading]


class ClientSampler:
    """每轮单独绑定一个直接启动的 Node，允许离线注入纯数值读取器。"""

    def __init__(self, reader: _Reader, parent_pid: int):
        self._reader = reader
        self._parent = parent_pid
        self._driver: int | None = None
        self._previous: _Frame | None = None
        self._retired: set[int] = set()
        self._retired_ns = 0
        self._failed = False
        self._lock = Lock()

    def _children(self, pid: int) -> tuple[int, ...]:
        children = self._reader.children(pid)
        _require(isinstance(children, tuple) and len(children) <= _MAX_PROCESSES)
        _require(all(_positive(child) and child <= _MAX_PID for child in children))
        _require(len(set(children)) == len(children))
        return children

    def _collect(self, driver_pid: int) -> _Frame:
        _require(_positive(self._parent) and self._parent <= _MAX_PID)
        _require(driver_pid != self._parent and driver_pid in self._children(self._parent))
        driver = _checked(self._reader.read(driver_pid))
        roots = self._children(driver_pid)
        _require(len(roots) == 1)
        root = roots[0]
        if self._previous is not None:
            _require(self._previous.driver.start == driver.start)
            _require(self._previous.browser_pid == root)
        pending = [(root, driver_pid)]
        readings: dict[int, Reading] = {}
        owners: dict[int, int] = {}
        while pending:
            pid, parent = pending.pop()
            _require(_positive(pid) and pid not in (driver_pid, self._parent))
            _require(pid not in owners and pid not in self._retired)
            owner = driver if parent == driver_pid else readings[parent]
            current = _checked(self._reader.read(pid))
            _require(current.start >= owner.start)
            readings[pid] = current
            owners[pid] = parent
            pending.extend((child, pid) for child in self._children(pid))
            _require(len(pending) + len(owners) <= _MAX_PROCESSES)
        return _Frame(driver, root, owners, readings)

    @staticmethod
    def _verify(old: _Frame, new: _Frame, *, same_frame: bool) -> None:
        _require(old.driver.start == new.driver.start and old.browser_pid == new.browser_pid)
        _require(new.driver.cpu_ns >= old.driver.cpu_ns)
        if same_frame:
            _require(new.owners == old.owners)
        for pid in old.readings.keys() & new.readings.keys():
            prior, current = old.readings[pid], new.readings[pid]
            _require(old.owners[pid] == new.owners[pid])
            _require(current.start == prior.start and current.cpu_ns >= prior.cpu_ns)

    def _commit(self, frame: _Frame) -> dict[str, int]:
        previous = self._previous
        if previous is not None:
            # 已退出辅助进程只保留最后观测到的 CPU，不延用 RSS 或猜测退出后的增量。
            exited = previous.readings.keys() - frame.readings.keys()
            self._retired_ns += sum(previous.readings[pid].cpu_ns for pid in exited)
            self._retired.update(exited)
        self._previous = frame
        live = frame.readings.values()
        total_ns = self._retired_ns + sum(item.cpu_ns for item in live)
        return {
            "browserRssBytes": sum(item.rss for item in live),
            "browserCpuMs": total_ns // _NS_PER_MS,
            "driverRssBytes": frame.driver.rss,
            "driverCpuMs": frame.driver.cpu_ns // _NS_PER_MS,
            "browserProcesses": len(frame.readings),
        }

    def sample(self, driver_pid: int) -> dict[str, int]:
        """输入本轮 Node PID，返回一帧独立计量。缺测、复用或归属变化抛 RuntimeError。"""
        with self._lock:
            _require(_positive(driver_pid) and driver_pid <= _MAX_PID)
            _require(not self._failed and self._driver in (None, driver_pid))
            self._driver = driver_pid
            self._failed = True
            try:
                first = self._collect(driver_pid)
                if self._previous is not None:
                    self._verify(self._previous, first, same_frame=False)
                last = self._collect(driver_pid)
                self._verify(first, last, same_frame=True)
                result = self._commit(last)
            except Exception:
                raise RuntimeError(_ERROR) from None
            self._failed = False
            return result


@cache
def _for_driver(parent_pid: int, driver_pid: int) -> ClientSampler:
    return ClientSampler(_Darwin(), parent_pid)


def sample_client(driver_pid: int) -> dict[str, int]:
    """按直接子进程 PID 返回单帧 RSS、累计 CPU 毫秒和浏览器进程数。缺证抛 RuntimeError。"""
    _require(_positive(driver_pid) and driver_pid <= _MAX_PID)
    _require(os.getenv("M0_CLIENT_SYNC") == "1")
    try:
        return _for_driver(os.getpid(), driver_pid).sample(driver_pid)
    except Exception:
        raise RuntimeError(_ERROR) from None
