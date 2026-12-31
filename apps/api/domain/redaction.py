# 本机离线分类只需当前章线索，不传节点路径或真实槽位名。
# 这里的降敏结果仍是内部数据，不构成向外部模型发送原文的许可。
import re
from dataclasses import replace

from apps.api.domain.tenders import Line

_LABELED = re.compile(
    r"(?:联系人|法定代表人|代理人|采购人|招标人|客户名称|投标人名称|单位名称|姓名|地址|电话|开户行|账号)"
    r"[ \t]*[：:][^，。；,;\n\r]*"
)
_CONTACT = re.compile(r"[\w.+-]{1,64}@[\w.-]{1,128}|\d{11,}[Xx]?")


def _mask(value: str) -> str:
    return _CONTACT.sub("【已隐去】", _LABELED.sub("【已隐去】", value))


def local_line(line: Line) -> Line:
    """按已选范围内的一行生成本机分类副本。保留原始引用和定位，原记录不变。"""
    return replace(
        line,
        text=_mask(line.text),
        chapter=_mask(line.chapter),
        node="",
        template="范本" if line.template else "",
        fields=("槽位",) if line.fields else (),
    )
