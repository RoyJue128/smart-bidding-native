# 校验正式排版任务的领取隔离与阶段门禁，模拟同项目同版被再次领取。
# 使用纯内存事务和合成文件，不启动数据库、转换器或真实私桶。
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from unittest.mock import Mock, patch
from uuid import UUID

import pytest

from apps.api.domain.assembly import adjustment, layout_states, styles
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import (
    LAYOUT_JOB,
    Artifact,
    Attachment,
    Layout,
    LayoutConfig,
    Page,
    Proof,
)
from apps.api.domain.operations import JobOwners
from apps.api.domain.records import Job
from apps.api.domain.workflow import Actor, Stage, authorize
from apps.api.services import layout_views
from apps.api.services.catalog import Tools
from apps.api.services.layout_files import Source, originals, read
from apps.api.services.layout_tasks import Claim, persist
from apps.api.services.library_lease import LeaseLost
from apps.api.services.uploads import PDF

ACTOR = Actor(UUID(int=1), 1, "样例")
STATE = Layout(1, 11, "1", "b" * 64, LayoutConfig(), job=4)
FILE = Artifact("orgs/1/" + "a" * 32, "c" * 64, 14)


@pytest.mark.parametrize("checkpoint", [False, True])
def test_reclaimed_same_project_version_cannot_publish(checkpoint: bool) -> None:
    before = STATE if checkpoint else replace(STATE, docx=FILE, status="rendering")
    after = (
        replace(before, status="rendering", docx=FILE)
        if checkpoint
        else replace(before, status="ready", pdf=FILE)
    )
    tx = Mock(actor=ACTOR)
    tx.job.return_value = Job(4, 1, 5, LAYOUT_JOB, "running", 25, "排版", False, True)
    tx.layout.return_value = before
    db = Mock()
    db.begin.return_value = nullcontext(tx)
    with pytest.raises(LeaseLost):
        persist(db, ACTOR, Claim(4, 2, before), after)
    tx.job.assert_called_with(4, True)
    tx.save_layout.assert_not_called()
    tx.transition.assert_not_called()
    tx.log.assert_not_called()


def test_explicit_style_change_revokes_six() -> None:
    stages = (Stage.CONFIRMED,) * 5 + (Stage.OPEN,)
    actual = layout_states(stages, True)
    assert actual == (*stages[:4], Stage.ACTIVE, Stage.REVIEW)
    with pytest.raises(BusinessError):
        authorize(actual, 6)
    assert layout_states((*stages[:4], Stage.OPEN, Stage.LOCKED), False)[-1] == Stage.LOCKED
    with pytest.raises(BusinessError):
        layout_states((*stages[:3], Stage.ACTIVE, Stage.REVIEW, Stage.REVIEW), True)


def test_suggestion_never_rewrites_font() -> None:
    config = LayoutConfig("2.20", "仿宋", "1.25", False)
    assert adjustment(config) == LayoutConfig(font_label="仿宋")
    assert adjustment(LayoutConfig()) is None
    styles(LayoutConfig("1.00"))
    styles(LayoutConfig("5.00", "黑体", "1.75"))
    for margin in ("0.99", "5.01", "2.0", "NaN", "3e-1"):
        with pytest.raises(BusinessError):
            styles(LayoutConfig(margin))


@pytest.mark.parametrize("expired", [True, False])
def test_recheck_lease_after_input_locks(expired: bool) -> None:
    tx = Mock(spec=JobOwners, actor=ACTOR)
    tx.job_owner.return_value = ACTOR
    job = Job(4, 1, 2, LAYOUT_JOB, "running", 10, "核验", False, True)
    locked = replace(job, expired=True) if expired else replace(job, revision=5)
    tx.job = Mock(side_effect=[job, locked])
    db = Mock()
    db.begin.return_value = nullcontext(tx)
    checkpoint = replace(STATE, status="rendering", docx=FILE)
    with (
        patch("apps.api.services.layout.job_input", return_value=(Mock(), STATE)),
        patch("apps.api.services.layout.save") as save,
    ):
        with pytest.raises(LeaseLost):
            persist(db, ACTOR, Claim(4, 2, STATE), checkpoint)
        save.assert_not_called()
    assert tx.job.call_count == 2 and all(call.args == (4, True) for call in tx.job.call_args_list)


def test_sources_stay_in_org_and_keep_version_order() -> None:
    store = Mock()
    content = b"%PDF-mock"
    store.read.return_value = content
    source = Source("r-d1-4", 5, 2, 8, 7, PDF, 2, FILE.key)
    pages = originals(store, ACTOR, (source, replace(source, section="t-details")))
    assert [(p.ref.section, p.ref.page) for p in pages] == [
        ("r-d1-4", 1),
        ("r-d1-4", 2),
        ("t-details", 1),
        ("t-details", 2),
    ]
    assert all(p.ref.revision == 2 and p.ref.asset == 5 and p.content == content for p in pages)
    assert all(p.ref.digest == sha256(content).hexdigest() for p in pages)
    with pytest.raises(BusinessError):
        originals(store, ACTOR, (replace(source, key="orgs/2/" + "c" * 32),))
    store.read.assert_called_once_with(ACTOR, 1, FILE.key)


def test_artifact_read_requires_digest_size_and_owner() -> None:
    store = Mock()
    data = b"%PDF-draft"
    store.read.return_value = data
    expected = replace(FILE, digest=sha256(data).hexdigest(), size=len(data))
    assert read(store, ACTOR, expected, PDF) == data
    for artifact in (
        None,
        replace(expected, size=len(data) + 1),
        FILE,
        replace(expected, key="orgs/2/" + "b" * 32),
    ):
        with pytest.raises(BusinessError):
            read(store, ACTOR, artifact, PDF)
    store.read.return_value = b"%PDF-edits"
    with pytest.raises(BusinessError):
        read(store, ACTOR, expected, PDF)


@pytest.mark.parametrize("bound", [True, False])
def test_unproven_attachment_never_reads_or_renders_private_page(bound: bool) -> None:
    tx = Mock(actor=ACTOR)
    db = Mock()
    db.begin.return_value = nullcontext(tx)
    documents = Mock()
    storage = Mock()
    ref = Attachment("r-d1-4", 5, 2, 1, "d" * 64)
    page = Page(1, "attachment", "r-d1-4", ref) if bound else Page(1, "attachment")
    proof = Proof("c" * 64, (), ("attachments", "attachments:r-d1-4:5:2:1"))
    state = replace(STATE, status="blocked", pdf=FILE, pages=(page,), proof=proof)
    with (
        patch("apps.api.services.layout.load"),
        patch("apps.api.services.layout_views._complete", return_value=state),
    ):
        with pytest.raises(BusinessError) as error:
            layout_views.preview(db, ACTOR, Tools(storage, documents, None), 1, 11, 1)
        storage.read.assert_not_called()
        documents.preview.assert_not_called()
        assert error.value.code == Code.LAYOUT
