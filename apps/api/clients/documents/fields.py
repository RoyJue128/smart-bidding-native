# 将隔离进程输出的文字行映射为可逐页核对的候选。只抽取显式字段或页证据。
# 缺失、歧义与置信度低的内容留给人工复核，不在这里裁决证书或合同效力。
import re
import unicodedata
from decimal import ROUND_DOWN, Decimal

from apps.api.clients.documents.ocr import Lines
from apps.api.domain.library import FieldValue

_LABELS = {
    "code": r"(?:证书编号|报告编号|统一社会信用代码|合同编号|资格证号|证号|编号|code)",
    "issuer": r"(?:发证(?:机关|单位|机构)|颁发(?:机关|单位|机构)|登记机关|签发单位|issuer)",
    "expires": r"(?:有效(?:期至|期截止|至|期)|到期日期|截止日期|expires)",
    "supplier": r"(?:供应商(?:名称)?|厂商|制造商|supplier)",
    "model": r"(?:产品型号|型号|规格型号|model)",
    "parameters": r"(?:技术参数|产品参数|参数|parameters)",
}
CERTIFICATE = ("code", "issuer", "expires")
CATEGORIES = {
    "company": CERTIFICATE,
    "qualification": CERTIFICATE,
    "contract": ("code", "stamp", "date", "scope"),
    "product": ("supplier", "model", "parameters"),
    "template": ("summary",),
    "history": (),
}
_PAGES = {
    "stamp": r"双方盖章|合同盖章页|甲方.{0,6}(?:盖章|签章)|乙方.{0,6}(?:盖章|签章)",
    "date": r"(?:签订日期|签订时间|签署日期|签约日期)\s*:?\s*\d{4}",
    "scope": r"合同供货范围|供货范围|设备清单|供货清单",
}
_DATE = re.compile(r"(\d{4})[-./年](\d{1,2})[-./月](\d{1,2})日?")
MAX_LENGTH = 2000


def _candidate(name: str, line: str, page: int) -> str:
    text = unicodedata.normalize("NFKC", line).strip()
    if name in _PAGES:
        if re.search(r"缺少|缺失|未提供|无盖章|未盖章|待补", text):
            return ""
        return str(page) if re.search(_PAGES[name], text) else ""
    if name == "summary":
        return text[:MAX_LENGTH]
    match = re.match(r"^[\s*#-]*" + _LABELS[name] + r"\s*[:：]\s*(.+)$", text, re.I)
    if not match:
        return ""
    value = match[1].strip()
    if name == "expires":
        dates = _DATE.findall(value)
        if not dates:
            return ""
        year, month, day = dates[-1]
        return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
    return value if len(value) <= MAX_LENGTH else ""


def _confidence(score: Decimal) -> str:
    # 向下截取，避免将低于 85% 的数值四舍五入成达标。
    return format((score * 100).quantize(Decimal("0.01"), rounding=ROUND_DOWN), "f")


def candidates(category: str, pages: tuple[Lines, ...]) -> tuple[FieldValue, ...]:
    """输入分类和逐页行记录，返回带页码及十进制百分比的候选字段。未知分类拒绝。"""
    result: dict[str, FieldValue] = {}
    for number, lines in enumerate(pages, 1):
        for text, score in lines:
            _collect(result, category, number, text, score)
    return tuple(result[k] for k in CATEGORIES[category] if k in result)


def _collect(
    result: dict[str, FieldValue], category: str, page: int, text: str, score: Decimal
) -> None:
    for name in CATEGORIES[category]:
        if name in result:
            continue
        value = _candidate(name, text, page)
        if value:
            result[name] = FieldValue(name, value, _confidence(score), page)
