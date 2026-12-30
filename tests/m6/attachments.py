"""用原件重绘结果区分整张缺页和换图。检查服务在附件失败时先拒绝再调用预览器。
仅授权封面和正文应可查看，其他页不暴露对象、图像或未核实的归属。
"""

from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from apps.api.clients.documents.parse import LocalDocuments
from apps.api.clients.storage import SupabaseStorage
from tests.m2.service import Group
from tests.m2.wire import denied
from tests.m3.materials import OPEN
from tests.m3.wire import route
from tests.m6.baseline import Baseline
from tests.m6.damage import PART, xml
from tests.m6.jobs import payload, stored
from tests.m6.paper import EMBED, IMAGE, _original
from tests.m6.pdf import _picture
from tests.m6.wire import CONFLICT, PAGES, Page, View, preview


def _objects(group: Group, item: View, base: Baseline, wrong: bool) -> None:
    state = stored(group, item)
    assert state.docx and state.pdf
    docx = payload(group, state.docx)
    with ZipFile(BytesIO(docx)) as source:
        body = xml(source.read(PART))
    keys = [node.attrib[EMBED] for node in body.iter(IMAGE)]
    assert len(keys) == 3 + int(wrong)
    if wrong:
        assert keys[0] == keys[1]
    expected = [_original(img) for img in base.originals[1:]]
    if wrong:
        expected.insert(0, expected[0])
    with OPEN(stream=payload(group, state.pdf), filetype="pdf") as pdf:
        assert len(pdf) == len(item.pages)
        pictures = [_picture(page) for page in pdf if page.get_image_info()]
        assert pictures == expected


def failures(group: Group, item: View, base: Baseline, *, wrong: bool) -> None:
    """未核实的页保留页号但隐藏来源，不能将后续证书、合同页错绑为缺失页。"""
    assert not next(c.passed for c in item.checks if c.key == "attachments")
    images = [p for p in item.pages if p.area == "attachment"]
    assert len(images) == 3 + int(wrong)
    if wrong:
        unknown = images[0]
        assert (
            unknown.section == ""
            and unknown.asset is unknown.revision is unknown.sourcePage is None
        )
    for p, original in zip(images[int(wrong) :], base.originals[1:], strict=True):
        ref = original.ref
        assert (p.section, p.asset, p.revision, p.sourcePage) == (
            ref.section,
            ref.asset,
            ref.revision,
            ref.page,
        )
    _objects(group, item, base, wrong)
    denied_pages(group, item, images)
    with patch.object(
        LocalDocuments, "preview", autospec=True, side_effect=LocalDocuments.preview
    ) as calls:
        for area in ("cover", "body"):
            preview(group, item, next(p.number for p in item.pages if p.area == area))
        assert calls.call_count == 2


def denied_pages(group: Group, item: View, images: list[Page]) -> None:
    """全量检查禁览范围，拒绝必须早于私桶读取和预览器调用。"""
    assert images
    storage: SupabaseStorage = group.app.state.storage
    with (
        patch.object(storage, "read", wraps=storage.read) as reads,
        patch.object(
            LocalDocuments, "preview", autospec=True, side_effect=LocalDocuments.preview
        ) as calls,
    ):
        for candidate in images:
            query = {"revision": item.revision, "page": candidate.number}
            reply = group.first.get(route(item, PAGES), params=query)
            denied(reply, 409, CONFLICT)
            assert set(reply.json()) == {"code", "message", "detail"} and not reply.json()["detail"]
        calls.assert_not_called()
        reads.assert_not_called()
