# 仅对合成的排版候选和历史副本注入双重故障，保留业务异常和安全的清理告警。
# 不连接数据库或存储，删除范围以本次实际写入的对象为准。
from dataclasses import replace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Storage
from apps.api.domain.records import Database
from apps.api.domain.review import Archive, Publication
from apps.api.services import exports, layout_tasks, review_state
from apps.api.services.layout_files import artifact
from apps.api.services.library_lease import LeaseLost
from apps.api.services.uploads import PDF, WORD
from tests import test_archive as archive
from tests import test_layout as layout


def _warning(log: pytest.LogCaptureFixture, event: str) -> None:
    assert log.messages == ['{"event":"' + event + '"}']
    assert log.records[0].levelname == "WARNING"
    assert log.records[0].exc_info is None and not log.records[0].args


@pytest.mark.parametrize("checkpoint", [True, False])
def test_layout_discard_preserves_failure(
    checkpoint: bool, caplog: pytest.LogCaptureFixture
) -> None:
    db = MagicMock(spec=Database)
    db.begin.return_value.__enter__.return_value.actor = layout.ACTOR
    storage = MagicMock(spec=Storage)
    raw, mime = (b"PK\x03\x04test", WORD) if checkpoint else (b"%PDF-test", PDF)
    file = artifact(f"orgs/1/{uuid4().hex}", raw, mime)
    before = (
        layout.STATE if checkpoint else replace(layout.STATE, status="rendering", docx=layout.FILE)
    )
    claim = layout_tasks.Claim(4, 2, before)
    state = (
        replace(before, status="rendering", docx=file)
        if checkpoint
        else replace(before, status="ready", pdf=file)
    )
    storage.read.return_value = raw
    storage.discard.side_effect = BusinessError(Code.OFFLINE)
    cause = LeaseLost() if checkpoint else BusinessError(Code.STALE)
    with (
        patch.object(layout_tasks, "_check"),
        patch.object(layout_tasks, "persist", side_effect=cause),
        pytest.raises(BusinessError) as error,
    ):
        layout_tasks._write(db, layout.ACTOR, claim, storage, state, raw)
    assert error.value.code == cause.code and error.value is cause
    storage.put.assert_called_once_with(layout.ACTOR, file.key, raw, mime)
    storage.discard.assert_called_once_with(layout.ACTOR, file.key)
    _warning(caplog, "layout_candidate_cleanup_failed")


@pytest.mark.parametrize("failure", ["discard", "recheck", "committed"])
def test_archive_cleanup_preserves_failure(failure: str, caplog: pytest.LogCaptureFixture) -> None:
    db, tx, storage = archive._prepare()
    raw = b"%PDF-formal"
    src = Publication("pdf", artifact(archive.PDF.artifact.key, raw, PDF))
    report = replace(archive.FINAL, files=(archive.DOCX, src))
    storage.read.return_value = raw
    storage.discard.side_effect = BusinessError(Code.OFFLINE)
    cause = BusinessError(Code.STALE)
    if failure == "discard":
        tx.archive_project.side_effect = cause
    else:
        tx.archive_project.return_value = Archive(1, 5, "submitted", 12, 9, 17)
        tx.receipt.side_effect = cause
        later = replace(archive.CURRENT, status="archived", revision=5)
        tx.project.side_effect = [
            archive.CURRENT,
            archive.CURRENT,
            BusinessError(Code.OFFLINE) if failure == "recheck" else later,
        ]
    with (
        patch.object(review_state, "published", return_value=report),
        patch.object(exports, "_receipt", return_value={"id": 1}),
        pytest.raises(BusinessError) as error,
    ):
        exports.archive(db, archive.ACTOR, storage, 1, archive.REQUEST, 4, "submitted", 12, True)
    assert error.value.code == cause.code and error.value is cause
    candidate = storage.put.call_args.args[1]
    assert candidate not in {src.artifact.key, archive.DOCX.artifact.key}
    if failure == "discard":
        storage.discard.assert_called_once_with(archive.ACTOR, candidate)
    else:
        storage.discard.assert_not_called()
    if failure == "committed":
        assert not caplog.records
    else:
        _warning(caplog, "archive_copy_cleanup_failed")
