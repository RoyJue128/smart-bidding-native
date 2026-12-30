# 管理企业资料与历史原件的稳定编号、版本绑定、软删除和异步任务关系。
# 本层不上传文件，不推断 OCR 结果或清洗内容，全部写入沿用编排层事务。
from uuid import UUID

from psycopg import sql

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry
from apps.api.domain.workflow import check_object
from apps.api.repositories.history import Catalog, table_for


def _id(row: tuple[object, ...] | None) -> int:
    if not row or type(row[0]) is not int:
        raise BusinessError(Code.STALE)
    return row[0]


def _refs(kind: str, identifier: int) -> tuple[int | None, int | None]:
    table_for(kind)
    return (identifier, None) if kind == "asset" else (None, identifier)


class LibraryStore(Catalog):
    def _file(self, item: Entry, old: Entry | None, key: str | None) -> tuple[int, str]:
        if key is None:
            if not old or old.file_id != item.file_id or old.file_revision != item.file_revision:
                raise BusinessError(Code.STALE)
            _, stored, _ = self.file_object_for_entry(old)
            return old.file_id, stored
        check_object(self.actor, self.actor.org, key)
        if old:
            self._deactivate(old)
        row = self.conn.execute(
            """insert into public.file_objects(org_id,object_key) values (%s,%s) returning id""",
            (self.actor.org, key),
        ).fetchone()
        return _id(row), key

    def file_object_for_entry(self, item: Entry) -> tuple[int, str, int]:
        """按条目查有效绑定，返回组织、键、版本。缺失或已撤下抛 STALE。"""
        row = self.conn.execute(
            """select object_key from public.file_objects where org_id=%s and id=%s
               and active and revision=%s""",
            (self.actor.org, item.file_id, item.file_revision),
        ).fetchone()
        if not row or not isinstance(row[0], str):
            raise BusinessError(Code.STALE)
        check_object(self.actor, self.actor.org, row[0])
        return self.actor.org, row[0], item.file_revision

    def _deactivate(self, item: Entry) -> None:
        result = self.conn.execute(
            """update public.file_objects set active=false where org_id=%s and id=%s
               and active and revision=%s""",
            (self.actor.org, item.file_id, item.file_revision),
        )
        if result.rowcount != 1:
            raise BusinessError(Code.STALE)

    def _write(self, item: Entry, columns: dict[str, object], old: Entry | None) -> int:
        table = sql.Identifier("public", table_for(item.kind))
        # 动态列仅来自固定映射。所有用户字段作为绑定值传递。
        if old is None:
            columns["org_id"] = self.actor.org
            command = sql.SQL("insert into {} ({}) values ({}) returning id").format(
                table,
                sql.SQL(",").join(map(sql.Identifier, columns)),
                sql.SQL(",").join(map(sql.Placeholder, columns)),
            )
        else:
            assignment = sql.SQL(",").join(
                sql.SQL("{}={}").format(sql.Identifier(k), sql.Placeholder(k)) for k in columns
            )
            command = sql.SQL("""update {} set {} where org_id=%(org)s and id=%(id)s
                            and version=%(previous)s and active returning id""").format(
                table, assignment
            )
            columns.update(org=self.actor.org, id=old.id, previous=old.revision)
        return _id(self.conn.execute(command, columns).fetchone())

    def _previous(self, item: Entry, replacing: bool) -> Entry | None:
        if not item.id:
            if item.revision != 1 or not replacing or item.job is not None:
                raise BusinessError(Code.BAD)
            return None
        old = self.entry(item.kind, item.id, True)
        if (old.category, old.project, old.source) != (item.category, item.project, item.source):
            raise BusinessError(Code.DENIED)
        if item.revision == old.revision:
            if replacing or item.job != old.job:
                raise BusinessError(Code.STALE)
        elif item.revision != old.revision + 1 or item.job is not None:
            raise BusinessError(Code.STALE)
        return old

    def save_entry(self, item: Entry, key: str | None = None) -> Entry:
        """按受控输入保存条目和可选新对象键，返回最新绑定。旧版或越界写入失败。"""
        table_for(item.kind)
        old = self._previous(item, key is not None)
        file_id, path = self._file(item, old, key)
        identifier = self._write(item, self._columns(item, path, file_id), old)
        if not old or old.revision != item.revision:
            self.conn.execute(
                """insert into private.library_versions
                   (org_id,asset_id,history_id,file_id,version) values (%s,%s,%s,%s,%s)""",
                (self.actor.org, *_refs(item.kind, identifier), file_id, item.revision),
            )
        return self.entry(item.kind, identifier)

    def remove_entry(self, item: Entry) -> None:
        """按已授权快照停用当前版本和原件，不物理删除。版本冲突抛 STALE。"""
        if self.entry(item.kind, item.id, True) != item:
            raise BusinessError(Code.STALE)
        self._deactivate(item)
        query = sql.SQL("""update {} set active=false,version=version+1 where org_id=%s
                          and id=%s and version=%s and active returning id""").format(
            sql.Identifier("public", table_for(item.kind))
        )
        _id(self.conn.execute(query, (self.actor.org, item.id, item.revision)).fetchone())

    def library_job(self, item: Entry, request: UUID, kind: str) -> int:
        """按条目、请求号及任务类型入队，返回任务号。旧版、重复绑定或跨库时拒绝。"""
        if kind not in {item.kind + "_parse", item.kind + "_index"}:
            raise BusinessError(Code.BAD)
        if self.entry(item.kind, item.id, True) != item or item.job is not None:
            raise BusinessError(Code.STALE)
        row = self.conn.execute(
            """insert into public.async_jobs
               (org_id,actor_id,input_revision,request_id,job_type,asset_id,history_id)
               values (%s,%s,%s,%s,%s,%s,%s) returning id""",
            (
                self.actor.org,
                self.actor.uid,
                item.revision,
                request,
                kind,
                *_refs(item.kind, item.id),
            ),
        ).fetchone()
        job = _id(row)
        query = sql.SQL("""update {} set job_id=%s where org_id=%s and id=%s
                          and version=%s and active returning id""").format(
            sql.Identifier("public", table_for(item.kind))
        )
        _id(self.conn.execute(query, (job, self.actor.org, item.id, item.revision)).fetchone())
        return job

    def job_entry(self, identifier: int, lock: bool = False) -> Entry:
        """取当前任务输入项，可锁定条目。被替换、删除或任务编号不一致时抛 STALE。"""
        row = self.conn.execute(
            """select asset_id,history_id,input_revision from public.async_jobs j
               where j.org_id=%s and j.id=%s and private.input_current(j)""",
            (self.actor.org, identifier),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)
        kind = "asset" if row[0] is not None else "history"
        target = row[0] or row[1]
        if type(target) is not int:
            raise BusinessError(Code.STALE)
        item = self.entry(kind, target, lock)
        if item.job != identifier or row[2] != item.revision:
            raise BusinessError(Code.STALE)
        return item
