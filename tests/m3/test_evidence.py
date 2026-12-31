"""检查原文像素参照能区分不同标包和不同版本，并识别高亮位置偏移。
这里只构造独立图像对照，不作为真实服务或浏览器通过的证据。
"""

import pytest

from tests.m2.materials import Upload
from tests.m3.materials import OPEN, ORIGINAL_DAY, addendum, packages
from tests.m3.sources import SCALE, _glyphs
from tests.m3.wire import Box, Clause


def _image(file: Upload, number: int) -> bytes:
    with OPEN(stream=file.body, filetype="pdf") as pdf:
        page = pdf[number - 1]
        ratio = 1800 / page.rect.width
        pixels = page.get_pixmap(matrix=SCALE(ratio, ratio), alpha=False)
        return bytes(pixels.tobytes("png"))


def _row(page: int, top: float) -> Clause:
    return Clause(
        id="sample",
        anchorId="sample",
        document=1,
        chapter="预标",
        number="1",
        page=page,
        bbox=Box(x0=0.05, y0=top, x1=0.99, y1=top + 0.08),
        uncertain=False,
        package="",
        table="metadata",
        section="sec-01",
        confidence=None,
        risk="amber",
        critical=False,
        star=False,
        source="rule",
        text="预标",
        original="预标",
        confirmed=False,
        template="",
        fields=[],
    )


def test_reject_same_line_in_wrong_package_or_wrong_row() -> None:
    source = packages()
    image = _image(source, 4)
    _glyphs(source, image, 4, "165", _row(4, 0.30))
    with pytest.raises(AssertionError):
        _glyphs(source, _image(source, 3), 4, "165", _row(4, 0.30))
    with pytest.raises(AssertionError):
        _glyphs(source, image, 4, "165", _row(4, 0.40))


def test_reject_same_page_number_different_document() -> None:
    source = packages()
    row = _row(1, 0.20)
    _glyphs(source, _image(source, 1), 1, ORIGINAL_DAY, row)
    with pytest.raises(AssertionError):
        _glyphs(source, _image(addendum(), 1), 1, ORIGINAL_DAY, row)
