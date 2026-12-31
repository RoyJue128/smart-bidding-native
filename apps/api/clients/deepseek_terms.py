# 从本次允许参考的文字中按出现次序提取业务对象、条件、义务、动作与量纲。
# 只输出受控词和有单位的非金额量，不复制未识别的词、原句、主体名或编号。
import re
import unicodedata
from decimal import Decimal

from apps.api.domain.errors import BusinessError, Code

_MAX_PARTS = 48
_MAX_CHARS = 8192
_CA = re.compile(r"(?<![A-Za-z0-9_])c\s*a(?![A-Za-z0-9_])", re.I)
_OBJECTS = """
数字证书 登录 口令 密码 凭据 续期 工具 跳过
条款 招标 投标 解读 项目 拆分 审阅 审查 补充 确认项 处理 建议 资格 资质 投标有效期
开标 投标截止 截止时间 起算点 保证金 保函 标包 选包 补遗 拆解 招标文件 投标文件 废标
否决 无效投标 红线 星号 评分标准 评分 得分 加分 扣分 原文 页码 定位 核对 确认 复核
证书 证照 业绩 合同 证明材料 清单 材料 资料 证据 缺口 证明 偏离 有效期 到期 过期
报价 价格 数量 单价 总价 预算 限价 金额 大写 零整比 基准价 漏项 税率 费用 币种
技术参数 技术 商务 响应 方案 措施 流程 方法 职责 分工 范围 计划 安排 节点 周期
实施 服务保障 应急响应 响应时间 响应时限 故障 恢复时间 修复时间 到场时间 支持 维护
严重 一般 紧急 重大 日常 定期 远程 现场 备件 更换 维修 工单 巡检 排查 停机 处置
安装 部署 调试 联调 施工 试运行 培训 课程 师资 考核 人员 团队 进度 延误 保障
供货期 履约 证明用途 兼容性 电磁兼容 同类 数据库 公告 截图 同类业绩 兼容测试 兼容服务
到场时限 处理时限 最大抗风速度 抗风速度 续航时间
期限 最迟 故障响应时间 培训期限 交货期限 施工期限 响应期限 履约期限
集中授课 上机 实操 演练 教学 交接 讲解 教材 学员 用户 岗位 制度 能力 范围 内容
备品 配件 库存 仓储 补货 降价 涨价 调高 调低 调增 调减 扩大 缩小 测算 后果 变化
不锈钢 铝合金 碳钢 工程塑料 塑料 钢制 复合材料 碳纤维
安全 质量 管理 风险 防护 设备 软件 硬件 系统 接口 数据 迁移 备份 恢复 容灾
最大输入功率 输入功率 功率 抗风 风速 外壳 材质 电压 容量 带宽 性能 续航 参数
质保期 保修期 服务期 工期 质保 保修 兼容 适配 信创 交付期限 交货期 交货 供货
交付 发货 到货 收货 初验 终验 售后 服务 验收 标准 指标 方式 条件 依据 文档
验收报告 测试报告 检测报告 证明文件 技术规格书 说明书 原厂 证书 认证 资质证书
营业执照 原件 复印件 合同 签订 签署 盖章 公章 电子签章 落款 日期 开始 生效
截止 付款 支付 预付款 计税 分项 计价 结算 大纲 目录 覆盖 章节 草稿 正文 撰写
编写 历史 版本 回退 范本 占位 待补充 冲突 排版 格式 附件 水印 预览 差异 终检
终审 签章 整改 豁免 定稿 导出 归档 红项 黄项 硬性 已确认 未确认 待处理 阶段
下一步 注意 重点 操作 待办 准备 暂不响应 响应文件 缺失 不足 联合体 分包 转包
""".split()
_ACTIONS = """
上调 下调 提高 降低 增加 减少 缩短 延长 提前 推迟 延期 暂停 取消 删除 新增 替换
调整 修改 核算 计算 导入 上传 下载 查看 查询 回看 变更 影响 比较 对比 差别 区别
补齐 补交 重新 修正 退回 申请 提交 提供 出具 具备 完成 签收 注册 备案 记录 保留
检测 验证 检查 测试 评估 管控 确保 避免 防止 说明 描述 列明 设计 编制 核验 执行
响应 到场 联系 通知 排除 修复 解决 受理 发出 接到 收到 通过 未通过 逾期 超期
""".split()
_OPERATORS = """
不应低于 不应高于 不得少于 不得超过 不得高于 不得低于 不低于 不高于 不少于 不多于
不能超过 不超过 不小于 不大于 至少 至多 最长 最短 最低 最高 最晚 等于 大于 小于 超过
少于 低于 高于 不含 包含 不接受 接受 不允许 允许 不得 不应 禁止 严禁 不可 无需
不需要 不必 不用 可不 未能 未按 不能 不可以 未提供 不具备 不予 不符合 不满足 非必须
必须 须 应当 应 需要 要求 可以 可选 仅限 限制 是否 如果 若 除非 否则 以及 或者
分别 同时 以上 以下 之前 之后 以内 之内 以外 之日起 起算 自 截至 前 后 内 未 不 无
""".split()
_ABBREVIATIONS = "AI API PDF DOCX OCR SLA CPU GPU UPS ISO IEC GB LAN VPN IP ERP SQL XML IT".split()
_TERMS = {term.casefold(): term for term in _OBJECTS + _ACTIONS + _OPERATORS + _ABBREVIATIONS}
_TERMS.update(
    {"<=": "不高于", ">=": "不低于", "≤": "不高于", "≥": "不低于", ">": "大于", "<": "小于"}
)
_WORD = "|".join(map(re.escape, sorted(_TERMS, key=len, reverse=True)))
_ZERO = "零〇一二两三四五六七八九"
_DIGITS = dict(zip(_ZERO, (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9), strict=True))
_FACTORS = {"十": 10, "百": 100, "千": 1000}
_NUMBER = rf"(?:[0-9]{{1,5}}(?:\.[0-9]{{1,3}})?|[{_ZERO}十百千]{{1,8}})"
_UNIT = (
    r"个?工作日|自然日|日历天|日历日|个?月|小时|分钟|年|天|日|周|秒|"
    r"千瓦|瓦|米每秒|m/s|kW|kV|W|V|GB|TB|Mbps"
)
_ORDINAL = r"(?:[1-9]|1[0-9]|20)"
# 仅在列表边界识别序号。冒号后的括号数字若跟量纲，仍须走业务数字校验。
ORDINAL = re.compile(
    rf"(?:^|(?<=[。\n;:,]))[ ]*(?:\({_ORDINAL}\)|{_ORDINAL}[、.)])"
    r"(?!\s*(?!日期|日志|日程|日常|项目|个人|分项|分析|分类|分组|分包|分值|年度|年限|台账|元素)"
    rf"(?:\d|%|元|万|亿|件|套|台|个|项|次|分|{_UNIT}))|"
    rf"(?:第|分|共|按){_ORDINAL}(?:步|阶段|点|部分|方面)",
    re.M | re.I,
)
MEASURE = re.compile(
    rf"(?<![.\dA-Za-z{_ZERO}十百千万亿])(?P<number>{_NUMBER})\s*(?P<unit>{_UNIT})(?![A-Za-z0-9])",
    re.I,
)
_TOKEN = re.compile(rf"{MEASURE.pattern}|(?P<word>{_WORD})|(?P<split>[。；;\n])", re.I)
_LABELS = re.compile(
    r"(?:项目名称|项目编号|标段编号|招标编号|合同编号|姓名|客户名称|联系人|电话|邮箱|单位名称|"
    r"客户|地址|开户行|账号|账户|投标人名称|招标人|采购人|公司名称|证件号)\s*[:：]\s*[^，。；,;\n]*"
)
_PRIVATE = re.compile(
    r"https?://\S+|[^\s，。；,;]*@[^\s，。；,;]*|[a-z0-9._-]{8,}|"
    r"\d{4}\s*年(?:\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?)?|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|"
    r"(?:人民币|￥|¥|\$)\s*[\d.,]+|"
    r"[\d.,]+\s*(?:亿|万)?[元圆]|[一-鿿]{2,24}(?:有限公司|股份公司|集团公司)",
    re.I,
)
_BOUNDARY = "分句"
_ABSTRACT = frozenset(_OPERATORS) | {_BOUNDARY}
_BUSINESS = frozenset(_TERMS.values()) - _ABSTRACT
_RATE = re.compile(r"报价|价格|税率|金额|总价|单价|费用|预算|限价|款项|人民币|[元圆￥¥$]")
_HARDWARE = re.compile(r"功率|电压|抗风|风速|容量|带宽|硬件|内存|存储|磁盘|业绩合同")
_UNITS = {
    "个月": "月",
    "个工作日": "工作日",
    "kw": "kW",
    "kv": "kV",
    "w": "W",
    "v": "V",
    "gb": "GB",
    "tb": "TB",
    "mbps": "Mbps",
    "m/s": "m/s",
}


def _chinese(number: str) -> int:
    value = 0
    digit = 0
    previous = 10000
    for char in number:
        if char in _DIGITS:
            if digit:
                raise BusinessError(Code.BAD)
            digit = _DIGITS[char]
        else:
            factor = _FACTORS[char]
            if factor >= previous or not digit and (value or factor != 10):
                raise BusinessError(Code.BAD)
            previous = factor
            value += (digit or 1) * factor
            digit = 0
    # “一百二”等口语省略写法可能是不同数量，不猜测缺失位。
    if digit and value and previous >= 100 and number[-2] not in "零〇":
        raise BusinessError(Code.BAD)
    return value + digit


def measurement(match: re.Match[str]) -> str:
    """统一受控计量值的汉字数词与单位，无法消歧的输入抛 BAD。"""
    number, unit = match["number"], match["unit"]
    value = Decimal(number) if number.isascii() else Decimal(_chinese(number))
    if unit == "年" and value >= 1000:
        raise BusinessError(Code.BAD)
    return format(value, "f") + _UNITS.get(unit.casefold(), unit)


def _token(match: re.Match[str]) -> str:
    if match["split"]:
        return _BOUNDARY
    if match["number"]:
        # W 也可能是金额缩写。只保留有对应技术主题且不处于报价上下文的参数。
        if re.search("[a-zA-Z瓦秒]", match["unit"]) and match["unit"] != "秒":
            prior = match.string[max(0, match.start() - 24) : match.start()]
            if not _HARDWARE.search(prior) or _RATE.search(prior):
                return ""
        return measurement(match)
    word = _TERMS[match["word"].casefold()]
    if word.isalpha() and word.isascii():
        left, right = match.span()
        before = match.string[max(0, left - 1) : left]
        after = match.string[right : right + 1]
        if re.search("[A-Za-z0-9]", before + after):
            return ""
    return word


def extract_terms(text: str) -> tuple[str, ...]:
    """重建有序的业务语义，不返回任意原文。无可用依据返回空，越界抛 BAD。"""
    if type(text) is not str or len(text) > _MAX_CHARS:
        raise BusinessError(Code.BAD)
    cleaned = _PRIVATE.sub(" ", _LABELS.sub(" ", unicodedata.normalize("NFKC", text)))
    # 仅在索引中归一化独立的 CA，保留传给模型的脱敏业务句及其他英文词。
    cleaned = _CA.sub("数字证书", cleaned)
    result: list[str] = []
    for match in _TOKEN.finditer(cleaned):
        word = _token(match)
        if not word or word == _BOUNDARY and (not result or result[-1] == word):
            continue
        result.append(word)
        if len(result) > _MAX_PARTS:
            raise BusinessError(Code.BAD)
    if result and result[-1] == _BOUNDARY:
        result.pop()
    if not _BUSINESS.intersection(result):
        return ()
    return tuple(result)


def topics(sentence: str) -> tuple[str, ...]:
    """输入已脱敏的完整句，返回辅助索引。无法解析的数词不猜值，由完整句承载条件。"""
    try:
        return extract_terms(sentence)
    except BusinessError as exc:
        if exc.code != Code.BAD:
            raise
        return ()
