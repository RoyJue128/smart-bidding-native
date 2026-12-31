# 会话仅在本进程持有，重启要求重新认证。所有受保护请求再次核对成员。
# 不记录账号密码、浏览器会话标识或上游令牌。
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Authenticator, Database
from apps.api.domain.workflow import Actor

MAX_SECONDS = 3600
RATE_LIMIT = 12
WINDOW = 60


@dataclass(frozen=True)
class Session:
    actor: Actor
    handle: UUID
    expires: datetime


class Sessions:
    def __init__(self, db: Database, provider: Authenticator) -> None:
        self._db = db
        self._auth = provider
        self._active: dict[str, Session] = {}
        self._lock = Lock()
        self._attempts: deque[float] = deque()

    def _limit(self) -> None:
        now = monotonic()
        # 内部部署只有少量账号，统一限制登录吞吐，不按可伪造的转发头计数。
        with self._lock:
            while self._attempts and now - self._attempts[0] >= WINDOW:
                self._attempts.popleft()
            if len(self._attempts) >= RATE_LIMIT:
                raise BusinessError(Code.BUSY)
            self._attempts.append(now)

    def login(self, account: str, password: str, previous: str) -> tuple[str, Session]:
        """校验账号并建立短会话，返回不透明标识和成员。限流、身份失效抛业务异常。"""
        self._limit()
        identity = self._auth.authenticate(account, password)
        if type(identity.seconds) is not int or identity.seconds < 1:
            raise BusinessError(Code.LOGIN)
        try:
            with self._db.begin(identity.uid) as tx:
                actor = tx.actor
                if actor.uid != identity.uid:
                    raise BusinessError(Code.LOGIN)
                tx.log(uuid4(), "登录", "会话", "成功")
        except BusinessError as error:
            # 无法建立成员关系和凭据错误使用同一提示，避免暴露未激活账号。
            if error.code in {Code.DENIED, Code.SESSION}:
                raise BusinessError(Code.LOGIN) from None
            raise
        now = datetime.now(UTC)
        with self._lock:
            self._active = {k: s for k, s in self._active.items() if s.expires > now}
            old = self._active.get(previous)
            if old and old.actor == actor:
                return previous, old
            self._active.pop(previous, None)
            key = token_urlsafe(32)
            session = Session(
                actor, uuid4(), now + timedelta(seconds=min(identity.seconds, MAX_SECONDS))
            )
            self._active[key] = session
            return key, session

    def resolve(self, key: str) -> Session:
        """根据不透明代号返回有效会话。过期、撤销、停用或组织变化统一抛 SESSION。"""
        with self._lock:
            session = self._active.get(key)
            if not session or session.expires <= datetime.now(UTC):
                self._active.pop(key, None)
                raise BusinessError(Code.SESSION)
        try:
            with self._db.begin(session.actor.uid) as tx:
                if tx.actor != session.actor:
                    raise BusinessError(Code.SESSION)
        except BusinessError as exc:
            if exc.code in {Code.SESSION, Code.DENIED}:
                with self._lock:
                    self._active.pop(key, None)
                raise BusinessError(Code.SESSION) from None
            raise
        # 等待成员查询时可能已在另一请求中退出。
        with self._lock:
            if self._active.get(key) is not session or session.expires <= datetime.now(UTC):
                raise BusinessError(Code.SESSION)
        return session

    def check(self, session: Session) -> None:
        """复查同一个进程内会话，退出、过期或伪造时抛 SESSION。成员在同次事务复核。"""
        with self._lock:
            if session.expires <= datetime.now(UTC) or not any(
                current is session for current in self._active.values()
            ):
                raise BusinessError(Code.SESSION)

    def logout(self, key: str, handle: UUID) -> None:
        """按当前会话和非凭证代号撤销，无返回。对其他会话的请求抛 DENIED。"""
        with self._lock:
            current = self._active.get(key)
            if current and current.handle != handle:
                raise BusinessError(Code.DENIED)
            self._active.pop(key, None)
        if current:
            with self._db.begin(current.actor.uid) as tx:
                if tx.actor != current.actor:
                    raise BusinessError(Code.SESSION)
                tx.log(uuid4(), "退出登录", "会话", "成功")
