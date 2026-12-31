"""验证阶段一的新回执字段和联调观测器。仅使用合成字段，不读取实例。
缺省兼容旧回执，错误类型、额外字段及越权位置必须逐项拒绝。
"""

import pytest
from pydantic import ValidationError

from tests.m3.wire import Clause
from tests.trial import ledger
from tests.trial.journey import TITLE


def _row(**extra: object) -> Clause:
    return Clause.model_validate(
        dict(
            id="c1",
            anchorId="d1-1",
            document=1,
            chapter="第一章",
            number="1",
            page=1,
            bbox=None,
            uncertain=False,
            package="1",
            table="metadata",
            section="sec-01",
            confidence="99.99",
            risk="green",
            critical=False,
            star=False,
            source="rule",
            text="核验",
            original="核验",
            confirmed=False,
            template="",
            fields=[],
            **extra,
        )
    )


def test_manual_despite_confidence() -> None:
    """旧行按原阈值判断，隔离行不受高置信与风险颜色影响。"""
    assert _row().isolated is False and not _row().manual
    assert not _row(isolated=False).manual
    assert _row(isolated=True).manual


@pytest.mark.parametrize("value", [0, 1, "true", "false", None])
def test_strict_isolation(value: object) -> None:
    with pytest.raises(ValidationError):
        _row(isolated=value)


def test_unexpected_field() -> None:
    with pytest.raises(ValidationError):
        _row(isolated=True, isolationReason="extra")


def _sample(text: str) -> dict[str, object]:
    return {"facts": [dict(ref="r1", cue="scoring", topics=["响应时间"], sentence=text)]}


def test_sentence_scope() -> None:
    """允许仅本次用途的业务句，拒绝将相同文字带到另一个字段。"""
    limit = "故障响应时间不超过2小时"
    ledger.verify_fields("tender-clause-extract", _sample(limit))
    question = dict(topics=["上调"], intent="review", sentence="报价上调后如何核对？")
    data = dict(stage=1, facts=["state:in_progress"], sources=[], question=question)
    ledger.verify_fields("assistant-message", data)
    item = dict(ref="r1", kind="title", terms=["培训"], sentence="培训服务方案")
    body = dict(category="general", scores=[], assets=[], history=[], facts=[], points=[item])
    ledger.verify_fields("section-draft-writer", body)
    for kind in ("evidence", "requirement", "parameter"):
        with pytest.raises(AssertionError):
            ledger.verify_fields(
                "section-draft-writer", {**body, "points": [{**item, "kind": kind}]}
            )
    with pytest.raises(AssertionError):
        ledger.verify_fields("assistant-message", {**data, "facts": [limit]})
    with pytest.raises(AssertionError):
        ledger.verify_fields(
            "assistant-message", {**data, "question": {**question, "sentence": "答" * 1001}}
        )
    with pytest.raises(AssertionError):
        ledger.verify_fields("tender-clause-extract", {"facts": [{**item, "cue": "x"}]})


@pytest.mark.parametrize(
    "text",
    [
        TITLE,
        "样本供应方",
        "联络样例",
        "第二包特有",
        "488万元",
        "内部编号",
        "报价上调后如何核对",
        "长" * 513,
        "",
    ],
)
def test_reject_out_of_scope(text: str) -> None:
    with pytest.raises(AssertionError):
        ledger.verify_fields("tender-clause-extract", _sample(text))
