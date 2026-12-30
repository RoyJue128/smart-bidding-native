# 对接阶段五离线排版端口。每次仅接收已授权的字节，不接收用户路径、令牌或网址。
# 不替调用方认定零差异或确认阶段。读取失败只暴露受控业务错误。
from threading import Lock

from apps.api.clients.documents.layout_office import convert
from apps.api.clients.documents.layout_pdf import heading_pages, verify_pdf
from apps.api.clients.documents.layout_read import number_toc, read_word
from apps.api.clients.documents.layout_word import compose
from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.layouts import Assembly, Extraction

_PDF = Lock()


class LocalRenderer:
    def assemble(self, source: Assembly) -> bytes:
        """根据冻结内容生成带真实目录页码的草稿 DOCX。源数据或转换不可用时拒绝。"""
        try:
            data = compose(source)
            first = convert(data)
            with _PDF:
                numbers = heading_pages(first)
            return number_toc(data, numbers)
        except BusinessError:
            raise
        except Exception:
            raise BusinessError(Code.OFFLINE) from None

    def render(self, docx: bytes) -> bytes:
        """从私桶检查点的本版 DOCX 转 PDF，运行失败抛 OFFLINE。"""
        return convert(docx)

    def inspect(self, docx: bytes, pdf: bytes) -> Extraction:
        """从成品提取正文、图像证据与通过项。无从核实的成品不放行。"""
        try:
            reading = read_word(docx)
            with _PDF:
                return verify_pdf(reading, pdf)
        except Exception:
            raise BusinessError(Code.OFFLINE) from None
