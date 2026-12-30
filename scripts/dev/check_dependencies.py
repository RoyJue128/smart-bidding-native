#!/usr/bin/env python3
# 在仓库根目录静态解析 API 的导入图，检查分层和依赖环。
# 不执行被检查模块，不加载项目环境。规则违规与解析失败使用不同退出码。
import ast
import sys
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

API = Path("apps/api")
PREFIX = "apps.api"
ENTRY = "apps.api.main"
LAYERS = {
    "routers": "routers",
    "services": "services",
    "domain": "domain",
    "clients": "adapters",
    "repositories": "adapters",
}
ALLOWED = {
    "routers": {"routers", "services"},
    "services": {"services", "domain"},
    "domain": {"domain"},
    "adapters": {"adapters", "domain"},
}
FORBIDDEN_IO = {"http", "socket", "sqlite3", "subprocess", "urllib"}
VIOLATION = 1
INPUT_ERROR = 2


def _modules() -> dict[str, Path]:
    modules: dict[str, Path] = {}
    for directory, children, files in API.walk(on_error=_raise_io):
        children[:] = sorted(name for name in children if not name.startswith("."))
        if any((directory / name).is_symlink() for name in children):
            raise ValueError("源码目录不能使用符号链接")
        for filename in sorted(files):
            if not filename.endswith(".py"):
                continue
            path = directory / filename
            stem = directory if filename == "__init__.py" else path.with_suffix("")
            name = ".".join(stem.parts)
            if path.is_symlink() or name in modules:
                raise ValueError(f"模块路径不唯一 {path}")
            if name not in {ENTRY, PREFIX} and _layer(name) not in ALLOWED:
                raise ValueError(f"未归入四层或入口 {path}")
            modules[name] = path
    if not modules:
        raise ValueError("没有找到 API 源码")
    return modules


def _raise_io(error: OSError) -> None:
    raise error


def _layer(name: str) -> str:
    part = name.removeprefix(PREFIX + ".").partition(".")[0]
    return LAYERS.get(part, "")


def _absolute(name: str) -> str:
    # 同时覆盖从仓库根和从 API 目录启动时可能出现的两种绝对导入。
    head = name.partition(".")[0]
    if head in LAYERS or head == "main":
        return f"{PREFIX}.{name}"
    if head == "api":
        return f"apps.{name}"
    return name


def _known_names(modules: dict[str, Path]) -> set[str]:
    names: set[str] = set()
    for module in modules:
        while module:
            names.add(module)
            module = module.rpartition(".")[0]
    return names


def _targets(node: ast.Import | ast.ImportFrom, package: str, known: set[str]) -> set[str]:
    if isinstance(node, ast.Import):
        return {_absolute(alias.name) for alias in node.names}
    base = node.module or ""
    if node.level:
        base = resolve_name("." * node.level + base, package)
    else:
        base = _absolute(base)
    # from package import submodule 同时会执行包初始化和子模块，普通属性仅依赖宿主。
    children = {f"{base}.{alias.name}" for alias in node.names}
    found = children & known
    return found or {base}


def _imports(path: Path, module: str, known: set[str]) -> list[tuple[int, str]]:
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeError, ValueError, RecursionError) as error:
        raise ValueError(f"无法解析 {path} 第 {getattr(error, 'lineno', '?')} 行") from None
    dependencies: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            try:
                targets = _targets(node, package, known)
            except (ImportError, ValueError):
                raise ValueError(f"相对导入越界 {path}:{node.lineno}") from None
            dependencies.extend((node.lineno, target) for target in sorted(targets))
    return dependencies


def _allowed(module: str, target: str) -> bool:
    if module == ENTRY:
        return True
    if target.partition(".")[0] == "apps":
        return _layer(target) in ALLOWED.get(_layer(module), set())
    if _layer(module) == "domain":
        head = target.partition(".")[0]
        return head in sys.stdlib_module_names and head not in FORBIDDEN_IO
    return True


def _edges(module: str, target: str, modules: dict[str, Path]) -> set[str]:
    edges: set[str] = set()
    # 引入子模块会先执行沿途包的 __init__，排除调用方自身已进入的父包。
    if target in modules:
        edges.add(target)
    parent = target.rpartition(".")[0]
    while parent:
        if parent in modules and parent != module and not module.startswith(parent + "."):
            edges.add(parent)
        parent = parent.rpartition(".")[0]
    return edges


def _check(modules: dict[str, Path]) -> bool:
    known = _known_names(modules)
    graph: dict[str, set[str]] = {module: set() for module in modules}
    passed = True
    for module, path in modules.items():
        for line, target in _imports(path, module, known):
            if not _allowed(module, target):
                print(f"{path}:{line} 违反四层依赖方向 {module} → {target}", file=sys.stderr)
                passed = False
            elif target.startswith(PREFIX + ".") and target not in known:
                raise ValueError(f"无法定位模块 {path}:{line} {target}")
            graph[module].update(_edges(module, target, modules))
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as error:
        print("循环依赖 " + " → ".join(error.args[1]), file=sys.stderr)
        passed = False
    return passed


def main() -> int:
    """无参数。放行返回 0，违规返回 1，源码或导入解析错误返回 2，无业务异常。"""
    try:
        modules = _modules()
        if not _check(modules):
            return VIOLATION
    except (OSError, ValueError) as error:
        print(f"依赖检查未完成 {error}", file=sys.stderr)
        return INPUT_ERROR
    print(f"API dependencies OK ({len(modules)} modules)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
