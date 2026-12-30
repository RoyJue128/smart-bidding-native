"""在正式任务入口注入可复现的两类置信度与定位缺失，判定逐条复核边界。
这些端口不识别文件、不运行真实模型，真实解析和本机抽取单独测量。
"""

from decimal import Decimal

from apps.api.domain.tenders import Candidate, Line, Package, Split
from tests.m1.scenarios import PROJECTS
from tests.m2.materials import PDF, pdf
from tests.m2.service import Group
from tests.m2.wire import Receipt, read
from tests.m3.review import batch, blocked
from tests.m3.wire import SCAN, finish, select, upload

TERMS = (
    "1.1 投标有效期120日",
    "1.2 支持远程调试",
    "1.3 第三方开发接入",
    "1.4 厂家培训",
    "1.5 项目验收",
    "1.6 现场培训",
    "1.7 ★不满足作否决投标处理",
)
OCR = ("0.8499", "0.8500", "1", "1", None, "1", "1")
PERCENT = ("100", "100", "84.99", "85.00", None, "99", "100")
UNKNOWN_POSITION = "6"


class Boundaries:
    def split(self, content: bytes, mime: str) -> Split:
        """仅为固定合成件提供预标位置，未知件拒绝。第六项故意不提供唯一定位。"""
        assert mime == PDF and content == pdf("limits", TERMS).body
        lines = []
        for index, text in enumerate(TERMS):
            key = str(index + 1)
            missing = key == UNKNOWN_POSITION
            top = (index + 1) / 10
            lines.append(
                Line(
                    key,
                    text,
                    "第一章",
                    f"1.{key}",
                    None if missing else 1,
                    None if missing else (0.06, top, 0.90, top + 0.07),
                    confidence=OCR[index],
                    uncertain=missing,
                )
            )
        return Split(1, (Package("all", "整本"),), tuple(lines))

    def extract(self, lines: tuple[Line, ...]) -> tuple[Candidate, ...]:
        """仅回传本章已知 ref 和候选分值，不能加入原文或确认标志。"""
        assert lines and all(line.text == TERMS[int(line.ref) - 1] for line in lines)
        return tuple(
            Candidate(row.ref, "metadata", "sec-01", PERCENT[int(row.ref) - 1]) for row in lines
        )


def calibration(group: Group) -> None:
    """预期恰好两条达到分界，缺失、低分、无定位和强制项一律不能误批。"""
    client = group.first
    body = upload(pdf("limits", TERMS))
    ticket = read(client.post(PROJECTS, json=body), Receipt, 202)
    pending = finish(client, ticket, SCAN)
    state = select(client, pending, "all")
    assert len(state.rows) == len(TERMS)
    for index, score in enumerate(("84.99", "85.00", "84.99", "85.00")):
        item = state.one(TERMS[index].replace(" ", ""))
        assert item.confidence is not None and Decimal(item.confidence) == Decimal(score)
    assert state.one("项目验收").confidence is None
    unknown = state.one("现场培训")
    assert unknown.uncertain and unknown.page is None and unknown.bbox is None
    assert state.one("否决投标").risk == "red"
    result = batch(client, state)
    assert {item.original for item in result.rows if item.confirmed} == {TERMS[1], TERMS[3]}
    assert batch(client, result) == result
    blocked(client, result)
