# 项目列表和六段快照均以成员所在组织为第一查询条件。
# 不在仓储内判定阶段准入、解析文档或处理用户口令。
from datetime import datetime

from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Project
from apps.api.domain.workflow import STAGES, Stage, check_object
from apps.api.repositories.core import Scoped

FILE_ROW = TypeAdapter(tuple[int, str, int])
PROJECT_ROW = TypeAdapter(tuple[int, str, int, str, int, datetime | None, list[Stage]])
_COLUMNS = """
    select p.id,p.title,p.revision,p.status,p.current_stage,p.bid_deadline,
        array(select s.state from public.project_stage_states s
              where (s.org_id,s.project_id)=(p.org_id,p.id) order by s.stage_no)
    from public.projects p where p.org_id=%s """


def _project(row: tuple[object, ...]) -> Project:
    identifier, title, revision, status, stage, deadline, states = PROJECT_ROW.validate_python(row)
    if len(states) != STAGES:
        raise BusinessError(Code.OFFLINE)
    return Project(identifier, title, revision, status, stage, deadline, tuple(states))


class Projects(Scoped):
    def file_object(self, identifier: int) -> tuple[int, str, int]:
        """按对象代号读取本组织有效的组织、键和版本。不可见或已撤下抛 DENIED。"""
        row = self.conn.execute(
            """select org_id,object_key,revision from public.file_objects f
               where org_id=%s and id=%s and active and not exists (
                   select from private.layout_artifacts a
                   where (a.org_id,a.file_id)=(f.org_id,f.id)) and not exists (
                   select from private.export_objects e
                   where (e.org_id,e.file_id)=(f.org_id,f.id))""",
            (self.actor.org, identifier),
        ).fetchone()
        if not row:
            raise BusinessError(Code.DENIED)
        org, key, version = FILE_ROW.validate_python(row, strict=True)
        check_object(self.actor, org, key)
        return org, key, version

    def new_project(self, title: str, deadline: datetime | None) -> int:
        """按成员、标题和可选开标时间建空项目，返回代号。阶段创建失败整笔回滚。"""
        row = self.conn.execute(
            """insert into public.projects(org_id,owner_user_id,title,bid_deadline)
               values (%s,%s,%s,%s) returning id""",
            (self.actor.org, self.actor.uid, title, deadline),
        ).fetchone()
        if not row or type(row[0]) is not int:
            raise BusinessError(Code.OFFLINE)
        self.conn.execute(
            """insert into public.project_stage_states (org_id,project_id,stage_no)
               select %s,%s,n from generate_series(1,%s) as n""",
            (self.actor.org, row[0], STAGES),
        )
        return row[0]

    def projects(self, keyword: str, status: str) -> list[Project]:
        """按关键词及状态返回本组织工作项目。仓储失败由事务层转换。"""
        rows = self.conn.execute(
            _COLUMNS
            + """
            and p.status in ('drafting','review') and (%s='all' or p.status=%s)
            and (strpos(lower(p.title),lower(%s))>0
                or strpos(lower(coalesce(p.tender_code,'')),lower(%s))>0)
            order by p.id desc""",
            (self.actor.org, status, status, keyword, keyword),
        )
        return [_project(row) for row in rows]

    def project(self, identifier: int, lock: bool = False) -> Project:
        """按代号取项目，写入前可锁定。其他组织与不存在均抛 DENIED。"""
        if lock:
            # 阶段数组是子查询，等待同行锁期间可能已换版，取得锁后另起语句读取。
            locked = self.conn.execute(
                "select id from public.projects where org_id=%s and id=%s for update",
                (self.actor.org, identifier),
            ).fetchone()
            if not locked:
                raise BusinessError(Code.DENIED)
        query = _COLUMNS + "and p.id=%s"
        row = self.conn.execute(query, (self.actor.org, identifier)).fetchone()
        if not row:
            raise BusinessError(Code.DENIED)
        return _project(row)
