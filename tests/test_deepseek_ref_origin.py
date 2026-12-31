"""抽取回环只在生成端指定合成引用。接收端只记录布尔结果。"""

import json
from collections import deque
from itertools import count
from uuid import UUID

import pytest

from apps.api.clients import deepseek_extract
from tests import test_deepseek_layout as layout
from tests import test_deepseek_privacy as privacy
from tests.deepseek_refs_stub import Issued, issued_refs
from tests.deepseek_stub import deepseek_stub


def _fixed(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    suffix = count(0xFAFAFAFAFAF1)

    def issue() -> UUID:
        value = UUID(f"{prefix}-abcd-4abb-9baa-{next(suffix):012x}")
        assert value.version == 4
        return value

    monkeypatch.setattr(deepseek_extract, "uuid4", issue)


@pytest.mark.parametrize("prefix", ("afbeacac", "a0472cac"), ids=("control", "collision"))
def test_signature_on_loopback(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    _fixed(monkeypatch, prefix)
    layout._verify(
        layout._rows(
            "授权委托人（签字或盖章）：" + layout._NAME + "，" + layout._SPEC,
            "须将验收资料提交" + layout._NAME + "。",
        )
    )


@pytest.mark.parametrize("prefix", ("afbeacac", "a0000cac"), ids=("control", "collision"))
def test_procurement_on_loopback(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    _fixed(monkeypatch, prefix)
    rows = privacy._procurement()
    safe: list[bool] = []

    def inspect(body: bytes) -> bool:
        safe.append(privacy._anonymous(body, refs))
        return True

    with deepseek_stub() as stub, issued_refs() as refs:
        stub.inspect = inspect
        gate = privacy._Gate(stub, private_names=deepseek_extract.private_names(rows))
        stub.client.bind(gate).extract(rows)
        assert safe == [True]
        assert stub.authenticated == 1


_FIRST = UUID("a0472cac-0000-4abb-9baa-fafafafafaf1").hex
_SECOND = UUID("a0472cac-0000-4abb-9baa-fafafafafaf2").hex


def _packet(
    *refs: str, skill: str = "tender-clause-extract", field: str = "", extra: str = ""
) -> bytes:
    facts = [{"ref": ref, "cue": "supply", "topics": [], "sentence": layout._SPEC} for ref in refs]
    data: dict[str, object] = {"facts": facts}
    if field:
        facts[0][field] = [extra] if field == "topics" else extra
    if extra and not field:
        data["points"] = [{"ref": extra}]
    payload = json.dumps({"skill": skill, "data": data}, ensure_ascii=False)
    system = {"role": "system", "content": "核对条款"}
    return json.dumps({"messages": [system, {"role": "user", "content": payload}]}).encode()


def _both_reject(body: bytes, refs: Issued | None) -> bool:
    # 两套独立检查器各自消费同一组已签发引用，断言只读布尔值。
    issued = refs.copy() if refs is not None else None
    return layout._private(body, issued) and not privacy._anonymous(body, refs)


@pytest.mark.parametrize("field", ("sentence", "topics", "cue", ""))
def test_same_value_elsewhere_is_still_detected(field: str) -> None:
    rejected = _both_reject(_packet(_FIRST, field=field, extra=_FIRST), deque([_FIRST]))
    assert rejected


def test_short_fragments_inside_ordinary_text_do_not_get_an_exemption() -> None:
    line = "核对 0-4-7-2 和 0 0 0 0。"
    rejected = _both_reject(_packet(_FIRST, field="sentence", extra=line), deque([_FIRST]))
    assert rejected


def test_no_untracked_forged_changed_or_reordered_ref() -> None:
    issued = deque([_FIRST, _SECOND])
    checks = [
        _both_reject(_packet(_FIRST), None),
        _both_reject(_packet(_FIRST), deque()),
        _both_reject(_packet(_SECOND, _FIRST), issued.copy()),
        _both_reject(_packet(_FIRST, _FIRST), issued.copy()),
        _both_reject(_packet(_FIRST.upper()), issued.copy()),
        _both_reject(_packet(_FIRST, skill="assistant-message"), issued.copy()),
        _both_reject(_packet("afbeacacabcd4abb9baafafafafafaf1"), issued.copy()),
    ]
    assert all(checks)


def test_original_identity_even_inside_an_issued_ref_is_detected() -> None:
    phone = UUID("abcdabcd-abcd-4abb-9baa-f" + layout._NUMBER).hex
    contact = UUID("abcdabcd-abcd-4abb-9baa-f" + privacy._PHONE.replace("-", "")).hex
    checks = [
        layout._private(_packet(phone), deque([phone])),
        not privacy._anonymous(_packet(contact), deque([contact])),
        layout._private(_packet(_FIRST, field="sentence", extra=layout._NAME), deque([_FIRST])),
        not privacy._anonymous(
            _packet(_FIRST, field="sentence", extra=privacy._MAIL), deque([_FIRST])
        ),
    ]
    assert all(checks)


def test_prefetched_reference_is_reserved_for_the_next_batch() -> None:
    issued = deque([_FIRST, _SECOND])
    first = layout._private(_packet(_FIRST), issued)
    second = layout._private(_packet(_SECOND), issued)
    replay = layout._private(_packet(_SECOND), issued)
    assert (first, second, replay) == (False, False, True)
