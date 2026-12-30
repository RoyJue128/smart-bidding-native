"""只在隔离的解析端口注入确定性小数，用于验证两端分界。
该端口没有识别能力，不参与真实 OCR、向量检索和界面验收。
"""

from decimal import Decimal

from apps.api.domain.library import FieldValue, Parsed
from tests.m2.materials import scan
from tests.m2.service import Group
from tests.m2.wire import ASSETS, Asset, hits, read, upload, wait, write


class ControlledFields:
    def parse(self, content: bytes, mime: str, category: str) -> Parsed:
        """接收已通过校验的证书，返回两个边界值和日期，类别不符时失败。"""
        assert category == "qualification" and content and mime in {"application/pdf", "image/png"}
        return Parsed(
            ("样例",),
            (
                FieldValue("code", "CERT-01", "84.99", 1),
                FieldValue("issuer", "示例", "85.00", 1),
                FieldValue("expires", "2099-01-01", "95.00", 1),
            ),
        )

    def preview(self, content: bytes, mime: str, page: int, alias: str) -> bytes:
        """校准件不提供图像，调用意味着错误复用了本例。"""
        raise RuntimeError("请使用真实文档服务做预览验收")


def calibrate(group: Group) -> None:
    """在真实上传及后台任务完成后核对 low，缺失或舍入跨界必须失败。"""
    client = group.first
    item = write(client, ASSETS, upload(scan(), "精度边界", category="qualification"))
    wait(client, item)
    asset = read(group.peer.get(f"{ASSETS}/{item.id}"), Asset)
    assert asset.status == "pending_review"
    fields = {field.name: field for field in asset.fields}
    for name, expected, low in (("code", "84.99", True), ("issuer", "85.00", False)):
        value = fields[name]
        assert value.confidence is not None and Decimal(value.confidence) == Decimal(expected)
        assert value.low is low and value.page == 1
    assert fields["code"].value == "Q-01"
    assert not hits(group.peer, "Q-01", "asset")
