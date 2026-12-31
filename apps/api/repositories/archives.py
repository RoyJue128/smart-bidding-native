# 只处理二次确认后的归档元数据与状态。已投复制件进入原历史清洗流程，弃标不建库。
# 本模块不复制或清除私桶文件，不替使用者推断是否交标，也不修改原定稿。
from uuid import UUID

from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Entry
from apps.api.domain.records import Project
from apps.api.domain.review import Archive, Publication
from apps.api.repositories.exports import ExportStore
from apps.api.repositories.library import LibraryStore

_MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_CODE = TypeAdapter(str)


class ArchiveStore(ExportStore, LibraryStore):
    def _history_copy(self, project: Project, snapshot: int, copy: Publication) -> Entry:
        report = self._report(project.id)
        if not report or report.status != "published" or report.snapshot != snapshot:
            raise BusinessError(Code.STALE)
        self._verify_published(report)
        choices = {f.format: f.artifact for f in report.files}
        kind = "pdf" if "pdf" in choices else "docx"
        original = choices[kind]
        artifact = copy.artifact
        if copy.format != kind or artifact.key in {item.key for item in choices.values()}:
            raise BusinessError(Code.BAD)
        if (artifact.digest, artifact.size) != (original.digest, original.size):
            raise BusinessError(Code.STALE)
        row = self.conn.execute(
            """select coalesce(tender_code,'')
               from public.projects where org_id=%s and id=%s""",
            (self.actor.org, project.id),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)
        # 确认归档的时间不代表线下投标日期。未提供的投标日期留空。
        entry = Entry(
            "history",
            project.title,
            _MIME[kind],
            source="system_archive",
            outcome="submitted",
            bid_code=_CODE.validate_python(row[0], strict=True),
            project=project.id,
        )
        return self.save_entry(entry, artifact.key)

    def _store_archive(
        self, record: Archive, request: UUID, copy: Publication | None, entry: Entry | None
    ) -> None:
        self.conn.execute(
            """insert into private.project_archives(org_id,project_id,revision,actor_id,
               request_id,mode,snapshot_id,format,sha256,byte_count,history_id,copy_id,job_id)
               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                self.actor.org,
                record.project,
                record.revision,
                self.actor.uid,
                request,
                record.mode,
                record.snapshot,
                copy.format if copy else None,
                copy.artifact.digest if copy else None,
                copy.artifact.size if copy else None,
                record.history,
                entry.file_id if entry else None,
                record.job,
            ),
        )
        status = "archived" if record.mode == "submitted" else "abandoned"
        cursor = self.conn.execute(
            """update public.projects set revision=revision+1,status=%s,is_historical_archive=%s
               where org_id=%s and id=%s and revision=%s and status in ('drafting','review')""",
            (
                status,
                record.mode == "submitted",
                self.actor.org,
                record.project,
                record.revision - 1,
            ),
        )
        if cursor.rowcount != 1:
            raise BusinessError(Code.STALE)

    def archive_project(
        self,
        project: int,
        revision: int,
        mode: str,
        snapshot: int | None,
        copy: Publication | None,
        request: UUID,
    ) -> Archive:
        """按已授权项目版本、模式和副本归档。返回历史与任务代号，冲突、错包或越权回滚。"""
        with self.conn.transaction():
            current = self.project(project, True)
            if current.revision != revision or current.status not in {"drafting", "review"}:
                raise BusinessError(Code.STALE)
            entry = None
            if mode == "submitted" and snapshot and copy:
                entry = self._history_copy(current, snapshot, copy)
                job = self.library_job(entry, request, "history_parse")
                saved = Archive(project, revision + 1, mode, snapshot, entry.id, job)
            elif mode == "abandoned" and snapshot is None and copy is None:
                saved = Archive(project, revision + 1, mode)
            else:
                raise BusinessError(Code.BAD)
            self._store_archive(saved, request, copy, entry)
            return saved
