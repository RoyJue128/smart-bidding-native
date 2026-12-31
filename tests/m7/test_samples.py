"""验证交给试用者的离线输入来自脱敏主样本且可直接导入。
只回读文档与表格，不启动服务或用业务结果生成期望值。
"""

import csv
from decimal import Decimal
from pathlib import Path

import pytest

from tests.m3.materials import OPEN
from tests.m4.materials import HEADERS
from tests.m6.pdf import TEXT
from tests.m7.samples import export_inputs


def test_offline_kit(tmp_path: Path) -> None:
    kit = tmp_path / "kit"
    export_inputs(kit)
    with OPEN(stream=(kit / "tender.pdf").read_bytes(), filetype="pdf") as doc:
        lines = ["".join(TEXT(page).split()) for page in doc]
        assert len(lines) == 6 and "488万元" in lines[1]
        assert "*1" in lines[1] and "*3" in lines[1]
        assert "表5.1" in lines[3] and "第六章" in lines[3]
        assert "标包2" in lines[4] and "165万元" in lines[4]
    with OPEN(stream=(kit / "reference-144.pdf").read_bytes(), filetype="pdf") as doc:
        assert len(doc) == 144 and all(TEXT(page).strip() for page in doc)
        assert "488" in "".join(TEXT(page) for page in doc)
    with (kit / "prices.csv").open(encoding="utf-8", newline="") as source:
        head, *rows = csv.reader(source)
    assert tuple(head) == HEADERS and len(rows) == 8
    assert [row[-1] for row in rows] == ["whole", *(["item"] * 6), "part"]
    assert sum(Decimal(row[1]) * Decimal(row[2]) for row in rows[:-1]) == Decimal("462")
    assert Decimal(rows[-1][2]) / Decimal(rows[0][2]) == Decimal("1.14")
    assert (kit / "parameters.csv").read_text().splitlines() == [
        "key,value",
        "powerW,750",
        "windMs,11",
        "shell,工程塑料",
    ]
    with pytest.raises(FileExistsError):
        export_inputs(kit)
