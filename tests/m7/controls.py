"""独立合成条款、格式与演练材料，验证两组绿色检查项和只读槽位缺证两种前态。
原件生成后全部走上传、人工复核和正式匹配路径，不对读回状态做补写。
"""

from tests.m1.scenarios import PROJECTS
from tests.m2.materials import Upload, pdf
from tests.m2.service import Group
from tests.m2.wire import Form, Receipt, read
from tests.m3.materials import CLOSE
from tests.m3.review import advance
from tests.m3.wire import SCAN, finish, select, upload
from tests.m4.decisions import _advance
from tests.m4.prices import offer, save, verify_totals
from tests.m4.wire import fetch, recalculate
from tests.m5.prepare import Start
from tests.m7.prepare import PURCHASER, SECONDARY, Case
from tests.m7.seed import _material
from tests.m7.wire import Page


def _original() -> Upload:
    shared = (
        "第一章 招标公告",
        "1.1 公告日期：2026-01-01",
        "1.2 项目说明；招标人：" + PURCHASER,
        "3.1 资格要求：电磁兼容型式试验报告",
        "3.3 同类业绩2023-01-01起35kV2项",
        "第三章 评标办法",
        "3.4 业绩评分基础1分每额外1项加0.5分",
        "3.7 技术服务评分：技术响应方案评分2分",
    )
    pack = (
        "标包 1",
        "第五章 供货要求",
        "2.5 ★最高投标限价488万元",
        "5.3 *3 兼容原生产智能监控系统承诺与证明",
        "5.4 最大输入功率≤800W",
    )
    templates = (
        "第六章 投标文件格式",
        "一、投标函【项目名称】",
        "二、开标一览表",
        "三、分项报价表",
        "四、商务偏离表",
        "五、技术偏离表",
        "六、技术服务方案",
    )
    return pdf(
        "declared",
        shared,
        pack,
        templates,
        ("标包 2", "第五章 供货要求", "2.5 ★最高投标限价165万元"),
    )


def _references(group: Group) -> list[Form]:
    result: list[Form] = []
    for purpose, kind in (("compatLetter", "兼容承诺"), ("compatProof", "兼容测试报告")):
        title = "演练监控系统" + kind
        summary = title + "，仅供本机流程核对"
        file = pdf(purpose, (title, summary))
        item = _material(group.first, "template", file, title, {"summary": summary})
        result.append({"id": item.id, "revision": item.revision, "purpose": purpose})
    return result


def complete(group: Group, inputs: Start, title: str = SECONDARY) -> Start:
    """真实复核独立的两份兼容材料，技术、关键和商务表均有对应条款。"""
    body = upload(_original(), title=title, deadline=CLOSE, maxBidLimitWan="488.00")
    client = group.first
    ticket = read(client.post(PROJECTS, json=body), Receipt, 202)
    state = advance(client, select(client, finish(client, ticket, SCAN), "1"))
    assert state.one(PURCHASER).confirmed
    priced = save(client, fetch(client, state), offer())
    verify_totals(priced)
    refs = _references(group)
    ready = recalculate(
        client, priced, materials=[*inputs.matched.materials, *refs], confirmed=True
    )
    evidence = ready.finding("STAR_3", "green").evidence
    assert {r["id"] for r in refs} == {p.id for p in evidence}
    assert ready.finding("POWER", "green").anchorId
    assert all(row.risk != "red" for row in ready.findings)
    return Start(_advance(group, ready), inputs.report, inputs.history)


def sparse(before: Case, page: Page) -> None:
    """保留原三项缺证预标，逐条对照只读节点和真实表格行列。"""
    assert page.canExport and page.summary.red == 0 and page.summary.legacy == 3
    assert (page.summary.open, page.summary.closed) == (5, 4)
    assert not any(i.rule == "AMOUNT" or i.waiver for i in page.issues)
    [threshold] = [
        p for p in before.base.segments if p.row == 6 and p.column == 3 and "15%" in p.text
    ]
    assert before.base.book.one(threshold.section).mode == "business"
    checks = [i for i in page.issues if i.kind == "consistency" and i.state == "open"]
    assert {i.rule for i in checks} == {"LEGACY_UNVERIFIED", "SIGN_DATE"}
    assert all(
        i.stage == 4
        and i.risk == "amber"
        and not i.section
        and not i.anchorId
        and (i.row, i.column) == (0, 0)
        for i in checks
    )
    expected = {("template", 2, 0), ("key", 3, 1), ("technical", 3, 1)}
    modes = {s.id: s.mode for s in before.base.book.sections}
    missing = [i for i in page.issues if i.rule == "PLACEHOLDER"]
    assert len(missing) == 3 and all(i.stage == 4 and i.risk == "amber" for i in missing)
    assert {(modes[i.section], i.row, i.column) for i in missing} == expected
    for item in missing:
        [part] = [
            p
            for p in before.base.segments
            if (p.section, p.row, p.column) == (item.section, item.row, item.column)
            and "【待补充：" in p.text
        ]
        assert (
            "单位" if modes[item.section] == "template" else "核对对应条款及偏离依据"
        ) in part.text
