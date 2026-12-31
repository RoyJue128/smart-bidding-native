# 根据阶段二服务筛选的红黄缺口代号，返回本机补救建议或偏离说明草稿。
# 不接收原文、身份和数值，不查询资料，不更改风险、报价或人工裁决。
from apps.api.domain.errors import BusinessError, Code

_GAP = "gap-remediation-advisor"
_DRAFT = "deviation-table-draft"
_ELIGIBLE = ("red", "amber")

# 字段只表示规则提示的核对方向。不能把「缺证明」改写成「产品不符合」。
_REMEDIES = {
    "CERTIFICATE": {
        "expiry": "核对有效期，必要时补交有效版本。",
        "certificate": "补充能证明适用范围的证书原件。",
        "deadline": "对照招标文件及有效补遗核实截止时间。",
    },
    "STAR_1": {
        "catalog": "核对拟投产品及版本与公告目录条目是否一致。",
        "screenshot": "补充能辨认产品和发布单位的目录截图。",
        "commitment": "对照招标文件规定格式补齐承诺书。",
    },
    "STAR_3": {
        "compatLetter": "按规定格式补齐兼容服务承诺书，核对签章。",
        "compatProof": "补充与拟投系统及版本对应的兼容测试证明。",
    },
    "PERFORMANCE": {
        "contract": "调取同类业绩合同原件。",
        "stamp": "核对双方盖章页。",
        "date": "补齐签订日期页。",
        "scope": "补齐能辨认设备与服务内容的供货范围页。",
        "voltage": "核对合同标注的电压等级。",
        "period": "对照业绩期限复核签约时间。",
        "count": "区分资格业绩和新增评分业绩，避免重复计入。",
    },
    "LIMIT": {
        "limit": "核对当前标包及有效补遗中的限价。",
        "price": "按统一单位复核分项报价与汇总表。",
        "warning": "对照当前预警比例复查报价，交由经办人核定。",
    },
    "OMISSION": {"omitted": "逐项对照招标清单和报价表，标明缺漏项并复核计价范围。"},
    "PARTS": {
        "whole": "核实整机报价及对应型号。",
        "parts": "核对零部件清单、计量单位和计价范围。",
    },
    "MANUAL": {"evidence": "证据不足。请对照当前条款，补充可定位的证明材料后重新核验。"},
}
_DEVIATIONS = {
    "POWER": {"powerW": "最大输入功率的差异需对照同型号、同工况的原厂参数页核实。"},
    "WIND": {"windMs": "作业抗风能力的差异需对照相同作业条件下的检测资料核实。"},
    "SHELL": {"shell": "外壳材质的差异需对照拟投型号的材料规格书核实。"},
}
_SKILLS = {
    _GAP: ("本机补救建议", _REMEDIES),
    _DRAFT: ("本机偏离草稿", _DEVIATIONS),
}


class OfflineAdvisor:
    def advise(self, skill: str, rule: str, risk: str, missing: tuple[str, ...]) -> str:
        """输入授权技能、规则、风险和字段代号，返回文字候选。越权抛 DENIED，格式错抛 BAD。"""
        if type(skill) is not str or type(risk) is not str:
            raise BusinessError(Code.BAD)
        if skill not in _SKILLS or risk not in _ELIGIBLE:
            raise BusinessError(Code.DENIED)
        if type(rule) is not str or type(missing) is not tuple:
            raise BusinessError(Code.BAD)
        label, rules = _SKILLS[skill]
        fields = rules.get(rule)
        if not fields or not 1 <= len(missing) <= len(fields):
            raise BusinessError(Code.BAD)
        if any(type(field) is not str or field not in fields for field in missing):
            raise BusinessError(Code.BAD)
        if len(set(missing)) != len(missing):
            raise BusinessError(Code.BAD)
        # 按固定顺序从白名单重建文字，重算时仅使用本次仍存在的原因。
        body = "".join(text for field, text in fields.items() if field in missing)
        return f"【{label} · 待核】{body}"
