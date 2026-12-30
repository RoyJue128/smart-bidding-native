# 后台短事务只负责续租，不持有文档、向量、网络或原业务事务。
# 业务处理退出时先停止并回收线程，任何失租都禁止发布或再领取。
from collections.abc import Callable
from threading import Event, Thread
from types import TracebackType
from typing import Self

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Database
from apps.api.domain.workflow import Actor
from apps.api.services.audit import scoped
from apps.api.services.catalog import library

RENEW_SECONDS = 20


class LeaseLost(BusinessError):
    """独立续租事务未能证明原任务仍可执行。"""

    def __init__(self) -> None:
        super().__init__(Code.JOB)


class LeaseWatch:
    def __init__(self, renew: Callable[[], None]) -> None:
        self.stop = Event()
        self._lost = Event()
        self._renew = renew
        self.thread = Thread(target=self._watch, name="library-lease")

    def _watch(self) -> None:
        try:
            while not self.stop.wait(RENEW_SECONDS):
                self._renew()
        except Exception:
            self._lost.set()

    def check(self) -> None:
        """检查最近一次续租结果，无返回，失租抛 LeaseLost。"""
        if self._lost.is_set():
            raise LeaseLost()

    def __enter__(self) -> Self:
        self.thread.start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.stop.set()
        self.thread.join()
        self.check()


def monitor(db: Database, actor: Actor, identifier: int, revision: int) -> LeaseWatch:
    """按原发起人及领取版本返回监视器。独立事务失效时退出上下文抛 LeaseLost。"""

    def renew() -> None:
        with scoped(db, actor) as tx:
            library(tx).renew_library_job(identifier, revision)

    return LeaseWatch(renew)
