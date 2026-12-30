"""在独立目录验证依赖门禁的放行与拒绝行为。
不写业务文件，也不把脚本缺失或解析崩溃视作拦截。
"""

import subprocess
import sys
from pathlib import Path
from shutil import copyfile

import pytest

CHECKER = Path("scripts/dev/check_dependencies.py")
API = Path("apps/api")


def _run_gate(root: Path) -> int:
    result = subprocess.run(
        [sys.executable, "-B", str(CHECKER)],
        cwd=root,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert b"Traceback" not in result.stderr + result.stdout
    return result.returncode


@pytest.fixture
def isolated_tree(tmp_path: Path) -> Path:
    source = Path(__file__).resolve().parents[1] / CHECKER
    assert source.is_file(), "尚未接入四层依赖门禁"
    (tmp_path / CHECKER.parent).mkdir(parents=True)
    copyfile(source, tmp_path / CHECKER)
    for layer in ("domain", "services", "routers", "clients", "repositories"):
        path = tmp_path / API / layer / "probe.py"
        path.parent.mkdir(parents=True)
        path.write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / API / "services/probe.py").write_text(
        "from apps.api.domain.probe import VALUE\n", encoding="utf-8"
    )
    assert _run_gate(tmp_path) == 0, "合法的编排层到领域层依赖应通过"
    return tmp_path


@pytest.mark.parametrize(
    ("module", "dependency"),
    [
        ("domain", "from apps.api.services.probe import VALUE"),
        ("domain", "from ..clients.probe import VALUE"),
        ("routers", "import apps.api.repositories.probe"),
        ("services", "import apps.api.clients.probe"),
        ("clients", "import apps.api.routers.probe"),
    ],
)
def test_reverse_or_cross_layer_import(isolated_tree: Path, module: str, dependency: str) -> None:
    path = isolated_tree / API / module / "invalid.py"
    path.write_text(f"{dependency}\n", encoding="utf-8")
    assert _run_gate(isolated_tree) != 0, "违规依赖未被拦截"


def test_dependency_cycle(isolated_tree: Path) -> None:
    domain = isolated_tree / API / "domain"
    (domain / "probe.py").write_text("import apps.api.domain.other\n", encoding="utf-8")
    (domain / "other.py").write_text("import apps.api.domain.probe\n", encoding="utf-8")
    assert _run_gate(isolated_tree) != 0, "同层循环未被拦截"
