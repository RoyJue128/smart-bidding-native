"""模拟返回只用于校验招标抽取的单章边界。
不接入模型服务，不创建外发流水，不依赖运行环境中的凭据。
"""

import json
import re
import socket
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest

from apps.api.clients.deepseek import MAX_BYTES, MAX_FACTS, Cue, prepare_chapter
from apps.api.clients.offline import OfflineExtractor, chapter_facts
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.tenders import Line


def _reply(ref: str, **extra: object) -> bytes:
    row: dict[str, object] = {"ref": ref, "cue": "trial", "confidence": "84.99"}
    return json.dumps({"candidates": [{**row, **extra}]}).encode()


@pytest.mark.parametrize("stage", [0, 1])
def test_simulation_resolves_only_ephemeral_local_positions(stage: int) -> None:
    chapter = prepare_chapter(stage, (Cue.COMPATIBILITY, Cue.TRIAL))
    payload = json.loads(chapter.payload())
    assert set(payload) == {"facts"}
    first, second = payload["facts"]
    assert set(first) == set(second) == {"ref", "cue"}
    assert first["cue"] == "compatibility" and second["cue"] == "trial"
    assert first["ref"] != second["ref"]
    (suggestion,) = chapter.validate_reply(_reply(second["ref"]))
    assert suggestion.index == 1 and suggestion.cue is Cue.TRIAL
    assert suggestion.confidence == "84.99"
    assert chapter.validate_reply(b'{"candidates":[]}') == ()


@pytest.mark.parametrize("stage", [-1, 2, 5, 6, True, False])
def test_cannot_open_other_stage_or_boolean_stage(stage: int) -> None:
    with pytest.raises(BusinessError) as caught:
        prepare_chapter(stage, (Cue.TRIAL,))
    assert caught.value.code is Code.STAGE


def test_cannot_reuse_reference_between_chapters_or_revisions() -> None:
    before = prepare_chapter(1, (Cue.TRIAL,))
    after = prepare_chapter(1, (Cue.TRIAL,))
    old = json.loads(before.payload())["facts"][0]["ref"]
    with pytest.raises(BusinessError):
        after.validate_reply(_reply(old))


@pytest.mark.parametrize(
    "overrides",
    [
        {"confirmed": True},
        {"tool": "preview"},
        {"package": "2"},
        {"doc_version": 1},
        {"chapter": "other"},
        {"risk": "green"},
        {"text": "RAW_MARKER"},
        {"cue": "compatibility"},
        {"cue": "unknown"},
        {"confidence": 85},
        {"confidence": True},
        {"confidence": "84.999"},
        {"confidence": "100.01"},
        {"confidence": "-1"},
        {"confidence": "NaN"},
    ],
)
def test_unknown_fields_kind_substitution_and_invalid_percent_rejected(
    overrides: dict[str, object],
) -> None:
    chapter = prepare_chapter(1, (Cue.TRIAL,))
    ref = json.loads(chapter.payload())["facts"][0]["ref"]
    with pytest.raises(BusinessError) as caught:
        chapter.validate_reply(_reply(ref, **overrides))
    assert caught.value.code is Code.BAD
    assert "RAW_MARKER" not in str(caught.value)


@pytest.mark.parametrize(
    "tamper",
    [
        lambda row: [row, row],
        lambda row: [row, {**row, "ref": "unknown"}],
        lambda row: [row, {}],
    ],
)
def test_invalid_batch_rejected_as_a_whole(
    tamper: Callable[[dict[str, str]], list[dict[str, str]]],
) -> None:
    chapter = prepare_chapter(1, (Cue.TRIAL, Cue.TRIAL))
    ref = json.loads(chapter.payload())["facts"][0]["ref"]
    row = json.loads(_reply(ref))["candidates"][0]
    with pytest.raises(BusinessError):
        chapter.validate_reply(json.dumps({"candidates": tamper(row)}).encode())


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"not-json",
        b"[]",
        b'{"tool":"preview","candidates":[]}',
        b'{"candidates":[{}],"candidates":[]}',
        b'{"candidates":null}',
        b"[" * 2048 + b"]" * 2048,
    ],
)
def test_no_permissive_parsing_of_untrusted_replies(raw: bytes) -> None:
    with pytest.raises(BusinessError) as caught:
        prepare_chapter(0, (Cue.TRIAL,)).validate_reply(raw)
    assert caught.value.code is Code.BAD


def test_documented_demo_is_reproducible_without_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    def deny_io(*args: object, **kwargs: object) -> None:
        pytest.fail("单章候选或模拟校验发起了网络访问")

    monkeypatch.setattr(socket.socket, "connect", deny_io)
    monkeypatch.setattr(socket, "getaddrinfo", deny_io)
    skill = Path("bidding-skills/tender-clause-extract/SKILL.md").read_text(encoding="utf-8")
    example, response = re.findall(r"```json\n([^\n]+)\n```", skill)
    anonymous = UUID(json.loads(example)["facts"][0]["ref"])
    monkeypatch.setattr("apps.api.clients.deepseek.uuid4", lambda: anonymous)
    sample_path = Path("sample_data/tender_sample_02_uav_grid_desensitized.md")
    sample = sample_path.read_text(encoding="utf-8")
    text = next(row for row in sample.splitlines() if "严重级故障" in row)
    line = Line("37", text, "第五章", "3.4", 3, (0.2, 0.1, 0.8, 0.5), "2", "0.61", node="p[37]")
    facts = chapter_facts((line,))
    chapter = prepare_chapter(1, tuple(cue for cue, _ in facts))
    assert chapter.payload() == example.encode()
    (suggestion,) = chapter.validate_reply(response.encode())
    cue, candidate = facts[suggestion.index]
    assert cue == suggestion.cue
    assert candidate.ref == line.ref
    assert suggestion.confidence == "72.50" and candidate.confidence == "61.00"
    assert OfflineExtractor().extract((line,)) == (candidate,)


def test_bounded_input_and_reply() -> None:
    chapter = prepare_chapter(0, (Cue.BOND,) * MAX_FACTS)
    assert len(json.loads(chapter.payload())["facts"]) == MAX_FACTS
    for values in ((), (Cue.BOND,) * (MAX_FACTS + 1)):
        with pytest.raises(BusinessError):
            prepare_chapter(1, values)
    with pytest.raises(BusinessError):
        chapter.validate_reply(b'{"candidates":[]}'.ljust(MAX_BYTES + 1))


@pytest.mark.parametrize("confidence", ["0", "0.00", "85", "100.00"])
def test_decimal_boundaries_remain_only_suggestions(confidence: str) -> None:
    chapter = prepare_chapter(1, (Cue.TRIAL,))
    ref = json.loads(chapter.payload())["facts"][0]["ref"]
    (suggestion,) = chapter.validate_reply(_reply(ref, confidence=confidence))
    assert suggestion.confidence == confidence
    assert not hasattr(suggestion, "confirmed")
