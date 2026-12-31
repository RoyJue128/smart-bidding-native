# 每次事务将已认证成员绑定到本次连接，读取有效组织。
# 仅使用限制角色，禁止跨事务复用身份或将连接送入业务层。
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Receipt
from apps.api.domain.workflow import Actor

RECEIPT: TypeAdapter[Receipt] = TypeAdapter(Receipt)


class Scoped:
    def __init__(self, conn: Connection[tuple[object, ...]], uid: UUID) -> None:
        self.conn = conn
        conn.execute("set local role workbench_api")
        conn.execute("set local statement_timeout = '5s'")
        conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (str(uid),))
        row = conn.execute(
            """select org_id, display_name_alias from public.user_profiles
               where id=%s and active and org_id=private.member_org()""",
            (uid,),
        ).fetchone()
        if not row or type(row[0]) is not int or not isinstance(row[1], str):
            raise BusinessError(Code.SESSION)
        self.actor = Actor(uid, row[0], row[1])

    def before(self, request: UUID, fingerprint: str) -> Receipt | None:
        """按主体及请求号串行化，返回已有回执或空。重用请求号且载荷不符抛 DUPLICATE。"""
        key = (self.actor.org, self.actor.uid, request)
        self.conn.execute("select pg_advisory_xact_lock(hashtextextended(%s,0))", (str(key),))
        row = self.conn.execute(
            """select fingerprint,receipt from private.operations
               where org_id=%s and actor_id=%s and request_id=%s""",
            key,
        ).fetchone()
        if not row:
            return None
        if row[0] != fingerprint:
            raise BusinessError(Code.DUPLICATE)
        return RECEIPT.validate_python(row[1], strict=True)

    def receipt(self, request: UUID, fingerprint: str, result: Receipt) -> None:
        """输入请求标识、载荷摘要及回执，同事务写入，无返回，异常回滚。"""
        self.conn.execute(
            """insert into private.operations(org_id,actor_id,request_id,fingerprint,receipt)
               values (%s,%s,%s,%s,%s)""",
            (self.actor.org, self.actor.uid, request, fingerprint, Jsonb(result)),
        )
