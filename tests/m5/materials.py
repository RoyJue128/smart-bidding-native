"""以 M4 的双包招标和原报价为底稿，在内存增加法定目录与冲突对照。
不修改样本，第二包目录和价格用于检查串包，试运行时间只能由人核实。
"""

from decimal import Decimal

from tests.m2.materials import Upload, _page
from tests.m3.materials import OPEN
from tests.m4.materials import Line, quote_rows, tender

TITLES = ("投标函", "开标一览表", "分项报价表", "商务偏离表", "技术偏离表", "技术服务方案")
OTHER = "备用包专属证明"
FIRST = "  人工首版\n保留段落与首尾空格  "
SECOND = "本轮成员补充的人工正文。"
CHANGED = "462.05"
UPPER = "人民币肆佰陆拾贰万元整"
REVISED_UPPER = "人民币肆佰陆拾贰万零伍佰元整"


def source() -> Upload:
    """返回仅含明确评分项、双包对照和两处冲突期限的内存 PDF。"""
    with OPEN(stream=tender().body, filetype="pdf") as doc:
        assert len(doc) == 3
        _page(
            doc,
            (
                "第三章 评标办法",
                "3.7 技术服务评分：技术响应方案评分2分",
                "第四章 合同条款",
                "4.2 试运行期限为两个月",
                "第五章 供货要求",
                "5.7 试运行期限为三个月",
            ),
        )
        doc.move_page(3, 2)
        _page(
            doc,
            (
                "第六章 投标文件格式",
                "一、投标函【单位】",
                "二、开标一览表",
                "三、分项报价表",
                "四、商务偏离表",
                "五、技术偏离表",
                "六、技术服务方案",
            ),
        )
        doc.move_page(4, 3)
        _page(doc, ("第六章 投标文件格式", "一、" + OTHER))
        return Upload("authoring.pdf", "application/pdf", bytes(doc.tobytes(no_new_id=True)))


def altered() -> tuple[Line, ...]:
    """提高一台整机单价一百元，五台总价增加五百元，拆件不重复计价。"""
    first, *others = quote_rows()
    assert (Decimal(first[1]), Decimal(first[2]), first[3]) == (
        Decimal("5"),
        Decimal("46"),
        "whole",
    )
    return ((first[0], "5", "46.0100", "whole"), *others)
