# 绑定本组织招标原件、补遗和回执，持久化页数与文件版本，保留旧锚点的来源。
# 文件内容仅在私桶，摘要用于去重，不能用摘要或文件号单独授权。
import re
from uuid import UUID

from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.records import Receipt
from apps.api.domain.tenders import Document, Tender
from apps.api.domain.workflow import check_object
from apps.api.repositories.projects import Projects

_INPUT = TypeAdapter(tuple[int, int])
_PRIMARY = "primary_tender"
_ADDENDUM = "addendum"
_HASH = re.compile("[0-9a-f]{64}")
_MIME = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class TenderFiles(Projects):
    def attach_tender(self, project: int, kind: str, mime: str, digest: str, key: str) -> Document:
        """按已上传私桶键、项目、类别、格式与摘要建立绑定。返回原件引用，越权或重复拒绝。"""
        self.project(project, True)
        check_object(self.actor, self.actor.org, key)
        if kind not in {_PRIMARY, _ADDENDUM} or mime not in _MIME or not _HASH.fullmatch(digest):
            raise BusinessError(Code.BAD)
        row = self.conn.execute(
            """with f as (
                   insert into public.file_objects(org_id,project_id,object_key)
                   values (%s,%s,%s) returning org_id,project_id,id,revision,object_key)
               insert into public.tender_documents
                 (org_id,project_id,file_id,revision,storage_path,doc_kind,mime,file_hash)
               select org_id,project_id,id,revision,object_key,%s,%s,%s from f
               returning id,file_id""",
            (self.actor.org, project, key, kind, mime, digest),
        ).fetchone()
        if not row:
            raise BusinessError(Code.STALE)
        identifier, file_id = _INPUT.validate_python(row, strict=True)
        return Document(identifier, file_id, 1, kind, mime, digest)

    def tender_receipt(self, project: int, digest: str) -> Receipt | None:
        """查项目中同摘要的补遗回执，未上传返回空。非法项目或摘要拒绝。"""
        self.project(project)
        if not _HASH.fullmatch(digest):
            raise BusinessError(Code.BAD)
        row = self.conn.execute(
            """select i.revision,i.job_id from public.tender_documents d
               join private.tender_inputs i on (i.org_id,i.project_id,i.doc_id)=
                   (d.org_id,d.project_id,d.id)
               where d.org_id=%s and d.project_id=%s and d.doc_kind='addendum'
                 and d.file_hash=%s""",
            (self.actor.org, project, digest),
        ).fetchone()
        if not row:
            return None
        version, job = _INPUT.validate_python(row, strict=True)
        return {"id": project, "revision": version, "job": job}

    def _bind_pages(self, state: Tender) -> None:
        for document in state.documents:
            result = self.conn.execute(
                """update public.tender_documents d set page_count=%(pages)s
                   from public.file_objects f
                   where (d.org_id,d.project_id,d.id,d.file_id,d.revision)=
                    (%(org)s,%(project)s,%(id)s,%(file)s,%(version)s)
                    and (d.doc_kind,d.mime,d.file_hash)=(%(kind)s,%(mime)s,%(digest)s)
                    and d.page_count in (0,%(pages)s)
                    and (f.org_id,f.project_id,f.id,f.revision)=
                      (d.org_id,d.project_id,d.file_id,d.revision) and f.active""",
                {
                    "org": self.actor.org,
                    "project": state.project,
                    "id": document.id,
                    "file": document.file_id,
                    "version": document.file_revision,
                    "kind": document.kind,
                    "mime": document.mime,
                    "digest": document.digest,
                    "pages": document.pages,
                },
            )
            if result.rowcount != 1:
                raise BusinessError(Code.STALE)

    def _bind_job(self, state: Tender, job: int) -> None:
        self.conn.execute(
            """insert into private.tender_inputs(org_id,project_id,revision,doc_id,job_id)
                values (%s,%s,%s,%s,%s)""",
            (self.actor.org, state.project, state.revision, state.documents[-1].id, job),
        )

    def record_review(
        self, project: int, revision: int, request: UUID, clause: str, action: str
    ) -> None:
        """按请求逐项记录用户和复核动作，无返回。非法版本、越权及重复确认拒绝。"""
        current = self.project(project, True)
        if revision not in {current.revision, current.revision + 1}:
            raise BusinessError(Code.STALE)
        if clause and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", clause):
            raise BusinessError(Code.BAD)
        self.conn.execute(
            """insert into private.tender_reviews
                (org_id,project_id,revision,request_id,actor_id,clause_ref,action)
                values (%s,%s,%s,%s,%s,%s,%s)""",
            (self.actor.org, project, revision, request, self.actor.uid, clause, action),
        )
