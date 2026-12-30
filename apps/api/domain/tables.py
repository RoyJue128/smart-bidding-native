# 用阶段二确认值生成只读表格和范本槽位，金额与大写共用报价引擎。
# 不持有模板文件或客户身份，不调用技能填数字和承诺。
from apps.api.domain.authoring import Node
from apps.api.domain.coverage import TABLES
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.matches import Matching
from apps.api.domain.pricing import totals
from apps.api.domain.tenders import Tender

_RISKS = {"green": "已满足", "amber": "需核对", "red": "存在否决风险"}
_ACTIONS = {
    "deferred": "暂不响应，转终审",
    "manual_note": "已记人工说明",
    "referenced_history": "已查历史",
    "added_asset": "已补材料",
}


def _deviations(mode: str, matched: Matching) -> list[str]:
    groups = {
        "key": {"redlines"},
        "business": {"qualification", "pricing", "scoring"},
        "technical": {"technical"},
    }
    actions = {d.finding: _ACTIONS[d.action] for d in matched.decisions}
    result = []
    for f in matched.findings:
        if f.group not in groups[mode]:
            continue
        location = f.anchor_id or "项目报价"
        result.append("｜".join((location, _RISKS[f.risk], f.reason, actions.get(f.id, ""))))
    return result or ["【待补充：核对对应条款及偏离依据】"]


def render_table(mode: str, matched: Matching) -> str:
    """按表类型和已确认匹配快照返回只读表格。未确认、未知类型或非法金额拒绝。"""
    if mode not in TABLES or matched.status != "confirmed":
        raise BusinessError(Code.AUTHORING)
    view = totals(matched.offer, None)
    text = [TABLES[mode], f"投标总价（万元）｜{view.totalWan}｜{view.rmb_upper}"]
    if mode == "details":
        text.append("名称｜数量｜万元单价｜万元小计｜计价范围")
        for row, amount in zip(matched.offer.rows, view.subtotalsWan, strict=True):
            role = "配件另列" if row.role == "part" else "计入总价"
            text.append("｜".join((row.item_name, row.qty, row.unit_price_wan, amount, role)))
        if any(row.role in ("part", "whole") for row in matched.offer.rows):
            text.append(
                f"配件合计 {view.partsWan} 万元｜零整比 {view.ratio or '【待补充：核对零整比】'}"
            )
    elif mode != "opening":
        text.extend(_deviations(mode, matched))
    return "\n".join(text)


def slots(node: Node, tender: Tender) -> tuple[str, ...]:
    """按当前范本锚点返回原有字段，非范本返回空。"""
    return next((c.line.fields for c in tender.clauses if c.id == node.anchor), ())


def rendered(node: Node, tender: Tender, matched: Matching, title: str) -> str:
    """输入锁定节点和同版授权来源，输出可核对正文。无依据保留待补充，未知模式拒绝。"""
    if node.mode in TABLES:
        base = render_table(node.mode, matched)
    elif node.mode == "template":
        base = node.title
    else:
        raise BusinessError(Code.BAD)
    view = totals(matched.offer, None)
    slots_by_name = {
        "项目名称": title,
        "项目编号": tender.tender_code,
        "标包": tender.package,
        "总报价": view.totalWan + "万元",
        "投标总价": view.totalWan + "万元",
        "金额大写": view.rmb_upper,
        "人民币大写": view.rmb_upper,
        "大写": view.rmb_upper,
    }
    fields = slots(node, tender)
    rows = [field + "：" + (slots_by_name.get(field) or f"【待补充：{field}】") for field in fields]
    if not fields and node.mode == "template":
        rows.append("【待补充：核对原件范本及签章位置】")
    return "\n".join((base, *rows))
