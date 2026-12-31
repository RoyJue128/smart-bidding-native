"""把 F7 人工核对过的样本字段与私桶页、当前招标锚点逐项对照。
区分候选、已采纳证据和被拒依据，检查本机建议不会改变确定性结论。
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from unittest.mock import patch

from apps.api.clients.offline import OfflineAdvisor
from apps.api.domain.library import Embedder, Hit, Library, Vector
from apps.api.domain.matches import Matches
from apps.api.repositories.database import Unit
from tests.m2.assets import _certificate, _pending, _review
from tests.m2.expiry import _register
from tests.m2.materials import certificate
from tests.m2.service import Group
from tests.m2.wire import ASSETS, Asset, Form, check_footer, denied, preview
from tests.m3.sources import _glyphs, _preview
from tests.m3.wire import route, tables
from tests.m4.materials import agreement, profile, tender
from tests.m4.prices import verify_totals
from tests.m4.wire import RECALC, Match, project, recalculate

REPORT = "电磁兼容型式试验报告"
SCOPE = "输电线路无人机巡检系统销售"
DRAFT = {"POWER", "WIND", "SHELL"}
MARKS = {
    "STAR_1": "数据库软件",
    "STAR_3": "原生产智能监控系统",
    "POWER": "最大输入功率",
    "WIND": "最大抗风速度",
    "SHELL": "铝合金",
    "LIMIT": "488万元",
    "CERTIFICATE": REPORT,
}
type Call = tuple[str, str, tuple[str, ...], str]


class Advice:
    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.local = OfflineAdvisor()

    def advise(self, skill: str, rule: str, risk: str, missing: tuple[str, ...]) -> str:
        """记录实际调用再返回原适配器结果。非法枚举和绿项即便被服务捕获也留证。"""
        self.calls.append((rule, risk, missing, skill))
        return self.local.advise(skill, rule, risk, missing)

    def verify(self, match: Match) -> None:
        """逐项核对实际调用与需要建议的缺口，零调用须有真实绿项对照。"""
        expected: list[Call] = []
        assert any(row.risk == "green" for row in match.findings)
        for row in match.findings:
            if row.risk == "green":
                assert not row.advice
                continue
            skill = "deviation-table-draft" if row.rule in DRAFT else "gap-remediation-advisor"
            assert row.advice and row.missing
            expected.append((row.rule, row.risk, tuple(row.missing), skill))
        assert expected and Counter(self.calls) == Counter(expected)


@dataclass(frozen=True)
class Proof:
    expired: Asset
    contracts: dict[str, Asset]
    bindings: list[Form]


def register(group: Group) -> Proof:
    """在两位成员间上传、复核并取得绑定版本。缺页及过期样本照原状留档。"""
    item = _pending(group, "qualification", certificate(), REPORT)
    expired = _review(group, item, _certificate(date(2026, 3, 1)))
    assert expired.risk == "expired"
    bindings: list[Form] = [
        {"id": expired.id, "revision": expired.revision, "purpose": "certificate"}
    ]
    contracts: dict[str, Asset] = {}
    for row in profile().contracts_performance:
        pending = _pending(group, "contract", agreement(row), "同类业绩" + row.code)
        asset = _review(
            group,
            pending,
            {
                "code": row.code,
                "stamp": "1",
                "date": "2",
                "scope": "3" if row.has_scope_page else "",
            },
        )
        assert asset.missing == ([] if row.has_scope_page else ["scope"])
        contracts[row.code] = asset
        bindings.append(
            {
                "id": asset.id,
                "revision": asset.revision,
                "purpose": "contract",
                "signedDate": row.signed_date.isoformat(),
                "voltageKv": str(row.voltage_kv),
                "scope": SCOPE,
            }
        )
    return Proof(expired, contracts, bindings)


def _anchors(group: Group, match: Match) -> None:
    state = tables(group.peer, match)
    assert all(row.confirmed and row.package in {"", "1"} for row in state.rows)
    for rule, token in MARKS.items():
        row = state.one(token)
        assert any(r.rule == rule and r.anchorId == row.anchorId for r in match.findings), rule
        if rule in {"STAR_1", "STAR_3", "CERTIFICATE"}:
            content = _preview(group.peer, state, row, "投标专员")
            _glyphs(tender(), content, 1 if rule == "CERTIFICATE" else 2, token, row)


def _proofs(group: Group, match: Match, proof: Proof) -> None:
    cert = match.finding("CERTIFICATE", "red")
    assert "expiry" in cert.missing
    assert any(page.id == proof.expired.id and page.page == 1 for page in cert.evidence)
    by_id = {a.id: a for a in [proof.expired, *proof.contracts.values()]}
    missing = proof.contracts["PERF-006"]
    assert any(
        r.rule == "PERFORMANCE"
        and r.risk == "amber"
        and "scope" in r.missing
        and any(p.id == missing.id for p in r.evidence)
        for r in match.findings
    )
    bound = set()
    for row in match.findings:
        for page in row.evidence:
            asset = by_id[page.id]
            assert page.kind == "asset" and page.revision == asset.revision
            assert 1 <= page.page <= asset.pages
            bound.add(asset.id)
        assert all(
            c.id not in {proof.expired.id, missing.id} for c in row.candidates if c.kind == "asset"
        )
    assert {proof.contracts[f"PERF-00{i}"].id for i in (1, 2, 3)} <= bound
    for asset, number in ((proof.expired, 1), (proof.contracts["PERF-001"], 3), (missing, 2)):
        body = preview(group.first, ASSETS, asset, number)
        check_footer(body, "内部管理员", number)


def _findings(match: Match) -> None:
    assert {i.group for i in match.findings} == {
        "redlines",
        "qualification",
        "scoring",
        "technical",
        "pricing",
    }
    assert {"catalog", "screenshot"} <= set(match.finding("STAR_1", "red").missing)
    assert {"compatLetter", "compatProof"} <= set(match.finding("STAR_3", "red").missing)
    match.finding("POWER", "amber")
    match.finding("WIND", "amber")
    match.finding("LIMIT", "green")
    assert match.performanceScore == "1.50" and match.performanceScore != "2.50"
    assert match.deduction == "2.00" and not match.decisions
    verify_totals(match)


def verify(group: Group, priced: Match, proof: Proof, observer: Advice) -> Match:
    """核对七个样本绑定、独立预标风险、候选与原文。禁止跨组织读取和写回。"""
    observer.calls.clear()
    match = recalculate(group.first, priced, materials=proof.bindings, confirmed=True)
    assert match.offer == priced.offer
    assert sorted(b["id"] for b in match.materials if isinstance(b["id"], int)) == sorted(
        [proof.expired.id, *(a.id for a in proof.contracts.values())]
    )
    _findings(match)
    observer.verify(match)
    _anchors(group, match)
    _proofs(group, match, proof)
    query = {"revision": match.revision}
    denied(group.other.get(route(match, "matches"), params=query), 403, "FORBIDDEN")
    denied(group.other.post(route(match, RECALC), json=match.form()), 403, "FORBIDDEN")
    return match


def top_one(group: Group, engine: Embedder) -> None:
    """同一向量分别查常规资料与未来截止的项目，核实过滤发生在取第一条之前。"""
    state = project(group.first, "未来截止日筛选对照", future=True)
    preferred = _register(group.first, date(2035, 5, 5), REPORT, "CERT-FIRST")
    valid = _register(group.first, date(2035, 5, 6), "电磁兼容证明", "CERT-NEXT")
    _register(group.other, date(2035, 5, 7), REPORT, "CERT-FIRST")
    assert group.counts(group.account.uid, "asset", preferred.id)
    vector = engine.embed(REPORT + " code CERT-FIRST")
    with group.db.begin(group.peer_uid) as unit:
        assert isinstance(unit, Matches) and isinstance(unit, Library)
        for term in ("NO-SAME-TERM-04", REPORT):
            ordinary = unit.search("asset", term, vector, 1)
            assert len(ordinary) == 1 and ordinary[0].id == preferred.id
            selected = unit.match_search(state.id, state.revision, "asset", term, vector, 1)
            assert len(selected) == 1
            assert (selected[0].id, selected[0].revision) == (valid.id, valid.revision)
    assert group.counts(group.account.uid, "asset", preferred.id)
    _service_ranking(group, state, preferred, valid)


def _service_ranking(group: Group, state: Match, preferred: Asset, valid: Asset) -> None:
    # 让三个高相关但在截止日前到期的对象占满普通检索的前三位。
    expired = {preferred.id}
    for code in ("CERT-SECOND", "CERT-THIRD"):
        expired.add(_register(group.first, date(2035, 5, 5), REPORT, code).id)
    assert len(expired) == 3
    observed: list[tuple[int, set[int], set[int]]] = []
    search = Unit.match_search

    def record(
        tx: Unit, project: int, revision: int, kind: str, keyword: str, vector: Vector, limit: int
    ) -> list[Hit]:
        hits = search(tx, project, revision, kind, keyword, vector, limit)
        if keyword == "电磁兼容型式试验":
            unfiltered = tx.search(kind, keyword, vector, limit)
            observed.append((limit, {h.id for h in unfiltered}, {h.id for h in hits}))
        return hits

    # 旁路记录实际参数和同向量的普通检索对照，原实现的命中按原顺序原样返回。
    with patch.object(Unit, "match_search", record):
        completed = recalculate(group.first, state)
    assert observed == [(3, expired, {valid.id})]
    row = completed.finding("CERTIFICATE", "red")
    assert not row.evidence
    assert {(p.kind, p.id, p.revision) for p in row.candidates} == {
        ("asset", valid.id, valid.revision)
    }
