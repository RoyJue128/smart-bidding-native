"""用版本化公开接口验收报价、导入与独立手算边界。
所有金额均为十进制字符串，错误路径逐次从服务重读同一份持久快照。
"""

from decimal import Decimal

import httpx

from tests.m2.materials import Upload
from tests.m2.service import Group
from tests.m2.wire import Form, Problem, denied, read, request
from tests.m3.wire import route, upload
from tests.m4.materials import BENCHMARKS, HEADERS, OFFERS, Line, profile, quote_rows
from tests.m4.wire import STAGE, Match, Preview, Saved, Trial, fetch

STANDARD = ("整机", "1", "462", "whole")
PRECHECK = "price-imports"
PRICES = "prices"
TEST_PARAMETERS = (("powerW", "750"), ("windMs", "11"), ("shell", "工程塑料"))


def rows(lines: tuple[Line, ...]) -> list[dict[str, str]]:
    """按导入表头打包受控行，列数不符拒绝。"""
    return [dict(zip(HEADERS, line, strict=True)) for line in lines]


def offer(*lines: Line, omitted: str = "0.00") -> Form:
    """生成完整手编报价。参数与已核对样本一致，不能自动接受舍入。"""
    specs = profile().proposed_technical_specs
    assert (specs.dock_max_input_power_w, specs.uav_max_wind_resistance_ms) == (750, 11)
    return {
        "rows": rows(lines or quote_rows()),
        "parameters": [{"key": k, "value": v} for k, v in TEST_PARAMETERS],
        "omittedWan": omitted,
        "roundingAccepted": False,
    }


def sheet(*lines: Line) -> Upload:
    """在内存拼装不含引用或公式的最小 UTF-8 表格。"""
    data = "\r\n".join(",".join(row) for row in (HEADERS, *lines))
    return Upload("prices.csv", "text/csv", data.encode())


def _import(item: Match, file: Upload, kind: str = "prices") -> Form:
    return upload(file, item.revision, kind=kind, ruleVersion=item.ruleVersion)


def save(client: httpx.Client, item: Match, form: Form) -> Match:
    """经确认接口保存，校验原回执幂等、刷新后报价汇总及版本。"""
    body = item.form(**form, confirmed=True)
    endpoint = route(item, PRICES)
    reply = read(client.put(endpoint, json=body), Saved)
    assert (reply.id, reply.revision) == (item.id, item.revision + 1)
    assert read(client.put(endpoint, json=body), Saved) == reply
    saved = fetch(client, reply)
    assert reply.totals == saved.totals
    return saved


def _invalid(group: Group, item: Match) -> None:
    url = route(item, PRECHECK)
    for values, field in (
        (("异常行", "0", "1", "item"), "qty"),
        (("过精", "1", "0.00001", "part"), "unitPriceWan"),
        (("角色", "1", "1", "unrecognized"), "role"),
    ):
        file = sheet(STANDARD, values)
        result = read(group.first.post(url, json=_import(item, file)), Problem, 422)
        assert result.code == "INVALID_REQUEST" and result.detail == {"row": 3, "field": field}
        assert fetch(group.peer, item) == item
    for key, bad in (
        ("qty", "1.001"),
        ("qty", "10000000000"),
        ("unitPriceWan", "10000000000"),
        ("unitPriceWan", "-1"),
        ("unitPriceWan", 1),
        ("qty", True),
    ):
        row = {**rows((STANDARD,))[0], key: bad}
        form = item.form(**{**offer(), "rows": [row]}, confirmed=True)
        assert group.first.put(route(item, PRICES), json=form).status_code == 422
        assert fetch(group.peer, item) == item


def _rounding(group: Group, item: Match) -> Match:
    lines: tuple[Line, ...] = (("甲", "1", "1.0050", "whole"), ("乙", "1", "1.0050", "item"))
    url = route(item, PRECHECK)
    accepted = read(group.first.post(url, json=_import(item, sheet(*lines))), Preview)
    assert (accepted.revision, accepted.ruleVersion) == (item.revision, item.ruleVersion)
    assert accepted.totals.subtotalsWan == ["1.01", "1.01"]
    assert accepted.totals.roundingRequired and accepted.totals.totalWan == "2.02"
    assert fetch(group.peer, item) == item
    form = accepted.offer.model_dump()
    form.update(previewHash=accepted.previewHash)
    endpoint = route(item, PRICES)
    assert group.first.put(endpoint, json=item.form(**form, confirmed=True)).status_code == 422
    form["roundingAccepted"] = True
    for who, override in (
        (group.peer, {}),
        (group.first, {"omittedWan": "0.01"}),
        (group.first, {"rows": rows(lines[::-1])}),
        (group.first, {"rows": rows((STANDARD,))}),
        (group.first, {"parameters": [{"key": "windMs", "value": "19"}]}),
    ):
        body = item.form(**{**form, **override}, confirmed=True)
        denied(who.put(endpoint, json=body), 409, "STALE_VERSION")
        assert fetch(group.peer, item) == item
    result = save(group.first, item, form)
    assert result.totals.totalWan == "2.02"
    stale = result.form(**form, confirmed=True)
    denied(group.first.put(endpoint, json=stale), 409, "STALE_VERSION")
    return result


def _trials(client: httpx.Client, item: Match) -> None:
    endpoint = route(item, "price-trials")
    for value, expected in (
        ("472", "36.06"),
        ("462", "35.00"),
        ("462.03", "35.00"),
        ("580", "45.00"),
        ("380", "25.00"),
    ):
        trial = read(client.post(endpoint, json=item.form(benchmarkWan=value)), Trial)
        assert trial.hypothetical and trial.score == expected
        if value == "462.03":
            # 若先把偏差显示值 -0.01 带回公式，会把 35.00 错算为 35.01。
            assert trial.deviationPct == "-0.01"
        if value == "472":
            assert (trial.benchmarkWan, trial.deviationPct) == ("472.000000", "-2.12")
    for size, _, benchmark in BENCHMARKS:
        trial = read(client.post(endpoint, json=item.form(validBidsWan=OFFERS[:size])), Trial)
        assert trial.benchmarkWan == benchmark and trial.hypothetical
    for rejected in ({"benchmarkWan": "0"}, {"benchmarkWan": "472", "validBidsWan": ["1"]}):
        assert client.post(endpoint, json=item.form(**rejected)).status_code == 422
    assert fetch(client, item) == item


def verify_totals(item: Match) -> None:
    """独立复核七项、配件和整机单价，不混用合计与单价。"""
    totals = item.totals
    assert totals.subtotalsWan == [
        "230.00",
        "54.00",
        "68.00",
        "18.00",
        "7.00",
        "45.00",
        "40.00",
        "52.44",
    ]
    assert (totals.totalWan, totals.limitWan, totals.partsWan, totals.ratio) == (
        "462.00",
        "488.00",
        "52.44",
        "1.14",
    )
    assert Decimal(item.offer.rows[0].unitPriceWan) == 46 and not totals.roundingRequired


def _parameters(group: Group, item: Match) -> Match:
    shell = profile().proposed_technical_specs.dock_shell_material
    assert "无铝合金" in shell and not any(mark in shell for mark in ('"', ",", "\n"))
    data = ("key,value\r\npowerW,750\r\nwindMs,11\r\nshell," + shell).encode()
    body = _import(item, Upload("params.csv", "text/csv", data), "parameters")
    response = group.first.post(route(item, PRECHECK), json=body)
    checked = read(response, Preview)
    assert checked.offer.rows == item.offer.rows
    assert {field.key: field.value for field in checked.offer.parameters} == {
        **dict(TEST_PARAMETERS),
        "shell": shell,
    }
    assert fetch(group.peer, item) == item
    result = save(
        group.first, item, {**checked.offer.model_dump(), "previewHash": checked.previewHash}
    )
    verify_totals(result)
    return result


def boundaries(group: Group, initial: Match) -> Match:
    """测预检、舍入、超限、零分母与缺漏项边界后保存主样本，拒绝试算回写。"""
    _invalid(group, initial)
    item = _rounding(group, initial)
    client = group.first
    zero = save(client, item, offer(("整机", "1", "0", "whole"), ("零件", "1", "1", "part")))
    assert zero.totals.ratio is None
    zero.finding("PARTS", "amber")
    equal = save(client, zero, offer(("整机", "1", "488", "whole")))
    assert not any(r.rule == "LIMIT" and r.risk == "red" for r in equal.findings)
    over = save(client, equal, offer(("整机", "1", "488.01", "whole")))
    over.finding("LIMIT", "red")
    denied(
        client.post(route(over, STAGE), json=request(over.revision, confirmed=True)),
        409,
        "MATCH_CONFLICT",
    )
    below = save(client, over, offer(omitted="69.29"))
    below.finding("OMISSION", "amber")
    veto = save(client, below, offer(omitted="69.30"))
    veto.finding("OMISSION", "red")
    denied(
        client.post(route(veto, STAGE), json=request(veto.revision, confirmed=True)),
        409,
        "MATCH_CONFLICT",
    )
    main = save(client, veto, offer())
    verify_totals(main)
    _trials(client, main)
    return _parameters(group, main)
