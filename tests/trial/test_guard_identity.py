"""用受控引用重放随机短片段碰撞。只针对联调观察器，不改正式生成函数。
相同内容出现在业务字段、其他路径或伪造引用时仍必须拒绝。
"""

import json
from uuid import UUID

import pytest

from tests.trial import guard_identity as identity

COLLISION = UUID("0726aaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
CLEAN = UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")


def _message(ref: str, **extra: str) -> bytes:
    fact = {"ref": ref, "sentence": "设备须防潮", **extra}
    envelope = dict(skill="tender-clause-extract", data={"facts": [fact]})
    messages = [
        {"role": "system", "content": "拆解"},
        {"role": "user", "content": json.dumps(envelope)},
    ]
    return json.dumps({"messages": messages}).encode()


@pytest.mark.parametrize("value", [CLEAN, COLLISION])
def test_random_collision(monkeypatch: pytest.MonkeyPatch, value: UUID) -> None:
    probe = identity.Probe()
    monkeypatch.setattr(identity, "uuid4", lambda: value)
    probe.capture(_message(probe.issue().hex))
    assert not probe.bad and not probe.exposed and not probe.issued


def test_ref_must_match_source_and_order(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = identity.Probe()
    monkeypatch.setattr(identity, "uuid4", lambda: COLLISION)
    with pytest.raises(AssertionError):
        probe.capture(_message(COLLISION.hex))
    probe.issue()
    with pytest.raises(AssertionError):
        probe.capture(_message(COLLISION.hex.upper()))


@pytest.mark.parametrize("field", ["cue", "alias", "private_ref", "sentence"])
def test_collision_outside_ref(monkeypatch: pytest.MonkeyPatch, field: str) -> None:
    probe = identity.Probe()
    monkeypatch.setattr(identity, "uuid4", lambda: COLLISION)
    probe.capture(_message(probe.issue().hex, **{field: COLLISION.hex}))
    assert probe.bad == 1 and probe.exposed


def test_ref_in_other_path(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = identity.Probe()
    monkeypatch.setattr(identity, "uuid4", lambda: COLLISION)
    packet = json.loads(_message(probe.issue().hex))
    packet["messages"][0]["ref"] = COLLISION.hex
    probe.capture(json.dumps(packet).encode())
    assert probe.bad == 1 and probe.exposed


def test_identity_even_inside_issued_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    probe = identity.Probe()
    value = UUID(identity.TEL + "a" * 21, version=4)
    monkeypatch.setattr(identity, "uuid4", lambda: value)
    probe.capture(_message(probe.issue().hex))
    assert probe.bad == 1 and probe.exposed
