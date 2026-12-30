"""通过工作台的版本化规则接口核对四类参数、重算、组织隔离和审计。
不直接更新规则表，不依赖宿主机已有数据或后台模型。
"""

from decimal import Decimal
from uuid import uuid4

import httpx

from tests.m2.wire import ASSETS, LOGS, RECORDS, RULES, Asset, Form, Rules, denied, read


def _rules(client: httpx.Client) -> Rules:
    return read(client.get(RULES), Rules)


def _form(prior: Rules, days: int, threshold: str) -> Form:
    return {
        **prior.model_dump(),
        "certWarnDays": days,
        "limitWarnPct": threshold,
        "requestId": str(uuid4()),
    }


def _invalid(client: httpx.Client, original: Rules) -> None:
    for field, rejected in (
        ("certWarnDays", (0, 731, True)),
        ("limitWarnPct", ("49.99", "100.01", "50.001", 95)),
        ("starSymbols", ([], ["*", "*"])),
        ("requiredContractPages", ([], ["stamp", "stamp"])),
        ("confidenceThreshold", ("0",)),
    ):
        for value in rejected:
            form = {**_form(original, 60, "95"), field: value}
            denied(client.put(RULES, json=form), 422, "INVALID_REQUEST")
    assert _rules(client) == original


def _save(client: httpx.Client, form: Form, expected: int) -> None:
    for _ in range(2):
        response = client.put(RULES, json=form)
        assert response.status_code == 200 and response.json() == {"revision": expected}
    saved = _rules(client)
    assert saved.revision == expected and saved.certWarnDays == form["certWarnDays"]
    assert Decimal(saved.limitWarnPct) == Decimal(str(form["limitWarnPct"]))
    assert saved.starSymbols == form["starSymbols"]
    assert saved.requiredContractPages == form["requiredContractPages"]


def _audit(client: httpx.Client) -> set[int]:
    result = client.get(LOGS)
    assert result.status_code == 200
    return {
        entry.id
        for entry in RECORDS.validate_json(result.content)
        if entry.result == "成功" and "规则" in entry.action
    }


def verify_rules(
    client: httpx.Client, peer: httpx.Client, other: httpx.Client, item: Asset
) -> None:
    """用六十天后到期的已复核样本校验规则生效，修改失败、跨组织或少审计均拒绝。"""
    before, independent = _rules(client), _rules(other)
    assert before.certWarnDays == 60 and Decimal(before.limitWarnPct) == Decimal("95")
    assert set(before.starSymbols) == {"*", "★", "▲"}
    assert set(before.requiredContractPages) == {"stamp", "date", "scope"}
    assert item.expiry == "expiring"
    _invalid(client, before)
    audited = _audit(client)
    url = f"{ASSETS}/{item.id}"
    first = _form(before, 1, "50")
    first.update(starSymbols=["★"], requiredContractPages=["date", "stamp"])
    _save(client, first, before.revision + 1)
    assert read(peer.get(url), Asset).expiry == "valid"
    denied(client.put(RULES, json=_form(before, 30, "90")), 409, "STALE_VERSION")
    latest = _rules(peer)
    _save(peer, _form(latest, 730, "100"), latest.revision + 1)
    assert read(client.get(url), Asset).expiry == "expiring"
    assert _rules(other) == independent
    assert len(_audit(client) - audited) == 2
    restored = _form(before, before.certWarnDays, before.limitWarnPct)
    restored["revision"] = latest.revision + 1
    _save(client, restored, latest.revision + 2)
