"""先检查独立预标和反例确实改变文档，避免把未生效的夹具认作业务拦截。
离线单测使用内存文件，不启动文档服务或浏览器。
"""

from io import BytesIO
from zipfile import ZipFile

from tests.m2.materials import _word
from tests.m3.materials import OPEN
from tests.m5.materials import source
from tests.m5.wire import Chapter
from tests.m6.baseline import LINE_ONE, LINE_TWO, TEXT, TITLE, split
from tests.m6.damage import PART, WORD, document, reorder, rewrite, typo
from tests.m6.prepare import FONT_CLAUSE, HEADING, HINT, advisory, restricted


def test_hard_font_is_only_in_control_tender() -> None:
    with (
        OPEN(stream=source().body, filetype="pdf") as before,
        OPEN(stream=restricted().body, filetype="pdf") as after,
    ):
        assert len(before) == len(after) == 6
        for index in range(len(before)):
            prior = before[index].get_text()
            actual = after[index].get_text()
            assert FONT_CLAUSE not in prior
            if index == 2:
                assert FONT_CLAUSE in actual.replace(" ", "") and actual.startswith(prior)
            else:
                assert actual == prior


def test_only_other_package_requires_original_font() -> None:
    with OPEN(stream=advisory().body, filetype="pdf") as source_file:
        first = source_file[2].get_text().replace(" ", "")
        second = source_file[4].get_text().replace(" ", "")
        assert HINT in first and HEADING in first and FONT_CLAUSE not in first
        assert "标包2" in second and FONT_CLAUSE in second


def test_fixture_changes_same_length_and_sequence() -> None:
    raw = _word((TITLE, LINE_ONE, "", LINE_TWO))
    for alter, expected in (
        (typo, [TITLE, LINE_ONE.replace("首段", "末段"), "", LINE_TWO]),
        (reorder, [TITLE, LINE_TWO, "", LINE_ONE]),
    ):
        payload = rewrite(raw, alter)
        assert [
            "".join(row.itertext()) for row in document(payload).findall(WORD + "p")
        ] == expected
        with ZipFile(BytesIO(raw)) as source_doc, ZipFile(BytesIO(payload)) as changed:
            assert source_doc.namelist() == changed.namelist()
            assert [n for n in changed.namelist() if source_doc.read(n) != changed.read(n)] == [
                PART
            ]
            assert len(changed.read(PART)) == len(source_doc.read(PART))


def test_expected_rows_preserve_whitespace_empty_lines_and_cells() -> None:
    item = Chapter(
        id="n1",
        parent="root",
        title=TITLE,
        scores=[],
        assets=[],
        anchor="",
        mode="text",
        mandatory=False,
        version=2,
        human=TEXT.replace("\n", "\r\n"),
        draft="不可取用",
        confirmed=True,
        history=[],
        hints=[],
        placeholders=[],
        fields=[],
    )
    assert [(s.row, s.column, s.text) for s in split(item)] == [
        (0, 0, TITLE),
        (1, 0, LINE_ONE),
        (2, 0, ""),
        (3, 0, LINE_TWO),
    ]
    item.mode = "details"
    item.human = "合计｜462.00｜\r｜ 空格 ｜零"
    assert [(s.row, s.column, s.text) for s in split(item)[1:]] == [
        (1, 1, "合计"),
        (1, 2, "462.00"),
        (1, 3, ""),
        (2, 1, ""),
        (2, 2, " 空格 "),
        (2, 3, "零"),
    ]
