# 只追加操作记录与设置版本。只读对外展示的台账摘要。
# 不接受请求正文、令牌、数据库错误或用户文件名作为日志字段。
from uuid import UUID

from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import MODELS
from apps.api.domain.records import Record, Settings
from apps.api.repositories.outbound import OutboundStore

ROW = TypeAdapter(Record)
MODE = TypeAdapter(tuple[int, bool, str | None])
_BUSINESS = """
    select a.id,a.created_at,p.display_name_alias,a.action,
        a.target_type||' '||a.target_id,a.result,null::text
    from public.audit_logs a """
_OUTBOUND = """
    select a.id,a.created_at,p.display_name_alias,a.skill_name,
        coalesce(a.project_id::text,'-')||' / '||a.segment_ref,a.status,a.model_name
    from public.llm_outbound_logs a """
_FILTER = """
    join public.user_profiles p on (a.org_id,a.actor_id)=(p.org_id,p.id)
    where a.org_id=%s and a.created_at >= now()-make_interval(days=>%s)
    order by a.created_at desc,a.id desc """


class Audit(OutboundStore):
    def log(self, request: UUID, action: str, target: str, outcome: str) -> None:
        """按请求、固定动作及对象代号追加审计，无返回，审计失败回滚业务。"""
        kind, _, identifier = target.partition("/")
        self.conn.execute(
            """insert into public.audit_logs(org_id,actor_id,request_id,action,target_type,
               target_id,result) values (%s,%s,%s,%s,%s,%s,%s)""",
            (self.actor.org, self.actor.uid, request, action, kind, identifier, outcome),
        )

    def records(self, outbound: bool, days: int) -> list[Record]:
        """按台账类别和天数返回摘要，失败抛事务异常。"""
        query = _OUTBOUND + _FILTER if outbound else _BUSINESS + _FILTER
        rows = self.conn.execute(query, (self.actor.org, days))
        return [
            ROW.validate_python(dict(zip(Record.__annotations__, row, strict=True))) for row in rows
        ]

    def settings(self, lock: bool = False) -> Settings:
        """读取组织最新设置，首次默认离线。锁竞争超时由事务层处理。"""
        if lock:
            self.conn.execute("select pg_advisory_xact_lock(%s)", (self.actor.org,))
        row = self.conn.execute(
            """select version,offline_enabled,selected_model from public.engine_settings
               where org_id=%s order by version desc limit 1""",
            (self.actor.org,),
        ).fetchone()
        if not row:
            return Settings(0, True)
        revision, offline, selected = MODE.validate_python(row, strict=True)
        return Settings(revision, offline, selected_model=selected)

    def _append(self, current: Settings, revision: int, offline: bool, model: str | None) -> None:
        if type(revision) is not int or revision != current.revision + 1:
            raise BusinessError(Code.STALE)
        self.conn.execute(
            """insert into public.engine_settings(org_id,version,offline_enabled,selected_model)
               values (%s,%s,%s,%s)""",
            (self.actor.org, revision, offline, model),
        )

    def save_mode(self, value: bool, revision: int) -> None:
        """按下一版本追加组织离线开关，沿用原选择。无返回，输入错误或版本冲突拒绝。"""
        if type(value) is not bool:
            raise BusinessError(Code.BAD)
        current = self.settings(lock=True)
        self._append(current, revision, value, current.selected_model)

    def save_model(self, value: str, revision: int) -> None:
        """输入白名单型号与下一版，保持离线偏好。无返回，非法型号或过期设置拒绝。"""
        if type(value) is not str or value not in MODELS:
            raise BusinessError(Code.BAD)
        current = self.settings(lock=True)
        self._append(current, revision, current.offline, value)
