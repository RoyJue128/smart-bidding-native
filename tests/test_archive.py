# 验证归档只能从不可变正式清单选择材料。历史件和原件不能共用对象键。
# 不读真实私桶或存放文件。
from dataclasses import replace
from typing import Protocol
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest

from apps.api.domain.errors import BusinessError
from apps.api.domain.layouts import Artifact
from apps.api.domain.library import Entry, Library, Storage
from apps.api.domain.operations import JobOwners
from apps.api.domain.records import Database, Job, Project
from apps.api.domain.review import Archive, Publication, Report, Reviews
from apps.api.domain.waivers import archived_file
from apps.api.domain.workflow import Actor, Stage
from apps.api.services import exports, review_state
from apps.api.services.layout_files import artifact
from apps.api.services.uploads import PDF as PDF_MIME

DOCX = Publication("docx", Artifact("orgs/1/" + "a" * 32, "a" * 64, 15))
PDF = Publication("pdf", Artifact("orgs/1/" + "b" * 32, "b" * 64, 7))
FINAL = Report(
    1,
    3,
    "2",
    "a" * 64,
    "d" * 64,
    "published",
    3,
    job=5,
    snapshot=12,
    formats=("docx", "pdf"),
    files=(DOCX, PDF),
)


def test_selected_artifact_only() -> None:
    assert archived_file(FINAL, 12) == PDF
    for selected in (DOCX, PDF):
        report = replace(FINAL, formats=(selected.format,), files=(selected,))
        assert archived_file(report, 12) == selected


def test_incomplete_manifest_or_wrong_snapshot() -> None:
    for report in (
        replace(FINAL, status="exporting"),
        replace(FINAL, files=(PDF,)),
        replace(FINAL, snapshot=13),
    ):
        with pytest.raises(BusinessError):
            archived_file(report, 12)


class _Unit(Reviews, Library, JobOwners, Protocol):
    """同一事务内复用已有历史库和任务归属端口。"""


ACTOR = Actor(UUID(int=2), 1, "内部一")
REQUEST = UUID(int=3)
CURRENT = Project(1, "演示", 4, "review", 6, None, (Stage.CONFIRMED,) * 6)


def _prepare() -> tuple[MagicMock, MagicMock, MagicMock]:
    db = MagicMock(spec=Database)
    unit = MagicMock(spec=_Unit)
    db.begin.return_value.__enter__.return_value = unit
    unit.actor = ACTOR
    unit.before.return_value = None
    unit.project.return_value = CURRENT
    return db, unit, MagicMock(spec=Storage)


def test_abandon_does_not_copy_or_enqueue() -> None:
    db, tx, storage = _prepare()
    tx.project.side_effect = [CURRENT, CURRENT, replace(CURRENT, status="abandoned", revision=5)]
    tx.archive_project.return_value = Archive(1, 5, "abandoned")
    result = exports.archive(db, ACTOR, storage, 1, REQUEST, 4, "abandoned", None, True)
    assert result.history is result.job is result.snapshot is None
    storage.put.assert_not_called()
    storage.read.assert_not_called()
    tx.archive_project.assert_called_once_with(1, 4, "abandoned", None, None, REQUEST)
    tx.library_job.assert_not_called()
    tx.log.assert_called_once()


def test_duplicate_archive_uses_one_new_object_and_one_task() -> None:
    db, tx, storage = _prepare()
    raw = b"%PDF-formal"
    src = Publication("pdf", artifact(PDF.artifact.key, raw, PDF_MIME))
    report = replace(FINAL, files=(DOCX, src))
    storage.read.return_value = raw
    tx.project.side_effect = [CURRENT, CURRENT, replace(CURRENT, status="archived", revision=5)]
    tx.archive_project.return_value = Archive(1, 5, "submitted", 12, 9, 17)
    tx.job.return_value = Job(17, None, 1, "history_parse", "queued", 0, "待处理", False, True)
    tx.job_owner.return_value = ACTOR
    tx.job_entry.return_value = Entry(
        "history", "合成", PDF_MIME, id=9, source="system_archive", project=1, job=17
    )
    with patch.object(review_state, "published", return_value=report):
        first = exports.archive(db, ACTOR, storage, 1, REQUEST, 4, "submitted", 12, True)
        tx.before.return_value = tx.receipt.call_args.args[-1]
        assert exports.archive(db, ACTOR, storage, 1, REQUEST, 4, "submitted", 12, True) == first
    assert (first.snapshot, first.job, first.history) == (12, 17, 9)
    key = storage.put.call_args.args[1]
    assert key.startswith("orgs/1/") and key != src.artifact.key
    storage.put.assert_called_once_with(ACTOR, key, raw, PDF_MIME)
    tx.archive_project.assert_called_once_with(
        1, 4, "submitted", 12, Publication("pdf", replace(src.artifact, key=key)), REQUEST
    )
    tx.library_job.assert_not_called()
    storage.discard.assert_not_called()
    tx.log.assert_called_once()


def test_bad_copy_discards_only_new_object() -> None:
    db, tx, storage = _prepare()
    raw = b"%PDF-formal"
    src = Publication("pdf", artifact(PDF.artifact.key, raw, PDF_MIME))
    report = replace(FINAL, files=(DOCX, src))
    storage.read.side_effect = [raw, raw + b"changed"]
    with patch.object(review_state, "published", return_value=report), pytest.raises(BusinessError):
        exports.archive(db, ACTOR, storage, 1, REQUEST, 4, "submitted", 12, True)
    key = storage.put.call_args.args[1]
    assert key != src.artifact.key
    storage.discard.assert_called_once_with(ACTOR, key)
    tx.archive_project.assert_not_called()
