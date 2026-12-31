#!/usr/bin/env python3
# 以 Python AST 和项目 ESLint 语法树检查业务代码、业务测试及开发脚本的体量。
# 仅报告位置和规则，不执行受检代码，不把解析器失效或配置缺失判为通过。
import ast
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryFile

FILE_LIMIT = 300
FUNCTION_LIMIT = 50
DEPTH_LIMIT = 3
WEB = Path("apps/web")
ROOTS = (Path("apps/api"), WEB / "src", Path("scripts/dev"), Path("tests"))
TS_SUFFIXES = {".ts", ".tsx", ".mts", ".cts"}
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
BLOCKS = (
    ast.If,
    ast.IfExp,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Match,
    ast.Try,
    ast.TryStar,
    ast.With,
    ast.AsyncWith,
)
VIOLATION = 1
INPUT_ERROR = 2
TIMEOUT = 60

# 从实际项目配置提取解析器和三条硬门禁。逐文件解析也覆盖 web 目录外的端到端用例。
ESLINT = """
import { readFileSync } from 'node:fs'
import { ESLint, Linter } from 'eslint'
const { files, limits } = JSON.parse(readFileSync(0, 'utf8'))
const config = await new ESLint().calculateConfigForFile('src/index.ts')
const rules = {}
for (const [name, limit] of Object.entries(limits)) {
  const rule = config?.rules?.[name]
  if (!rule || rule[0] !== 2 || rule[1] !== limit) process.exit(2)
  rules[name] = rule
}
const linter = new Linter()
const findings = []
for (const file of files) {
  const messages = linter.verify(readFileSync(file, 'utf8'), [{
    files: ['**/*.ts', '**/*.tsx', '**/*.mts', '**/*.cts'],
    languageOptions: config.languageOptions,
    rules,
  }], { filename: file.split('/').at(-1), allowInlineConfig: false })
  for (const item of messages) {
    if (item.fatal || !Object.hasOwn(rules, item.ruleId)) {
      process.stderr.write(file + ':' + (item.line ?? 1))
      process.exit(2)
    }
    findings.push([file, item.line, item.ruleId])
  }
}
process.stdout.write(JSON.stringify(findings))
"""


def _raise_io(error: OSError) -> None:
    raise error


def _sources() -> list[Path]:
    paths: list[Path] = []
    for root in ROOTS:
        if not root.is_dir():
            continue
        for directory, children, files in root.walk(on_error=_raise_io):
            children[:] = sorted(name for name in children if not name.startswith("."))
            if any((directory / name).is_symlink() for name in children):
                raise ValueError("受检目录不能包含符号链接")
            paths.extend(directory / filename for filename in sorted(files))
    paths.extend(path for path in WEB.glob("*") if path.suffix in TS_SUFFIXES)
    sources = [path for path in paths if path.suffix in TS_SUFFIXES | {".py"}]
    if not sources or any(path.is_symlink() for path in sources):
        raise ValueError("未找到可检查的本地源码或含符号链接")
    return sources


def _function_size(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> int:
    start = node.lineno
    if not isinstance(node, ast.Lambda) and node.decorator_list:
        start = node.decorator_list[0].lineno
    if node.end_lineno is None:
        raise ValueError("语法树缺少函数末行")
    return node.end_lineno - start + 1


def _visit(node: ast.AST, depth: int, issues: list[tuple[int, str]]) -> None:
    if isinstance(node, FUNCTIONS):
        depth = 0
        if _function_size(node) > FUNCTION_LIMIT:
            issues.append((node.lineno, "max-lines-per-function"))
    if isinstance(node, BLOCKS):
        depth += 1
        if depth > DEPTH_LIMIT:
            issues.append((node.lineno, "max-depth"))
    for child in ast.iter_child_nodes(node):
        # elif 的语法树是同列的嵌套 If，与 else 中真正再嵌套的 if 区分。
        sibling = (
            isinstance(node, ast.If)
            and isinstance(child, ast.If)
            and child in node.orelse
            and child.col_offset == node.col_offset
        )
        _visit(child, depth - int(sibling), issues)


def _python(path: Path) -> int:
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except (SyntaxError, ValueError) as error:
        raise ValueError(f"无法解析 {path}:{getattr(error, 'lineno', '?')}") from None
    issues: list[tuple[int, str]] = []
    if len(source.splitlines()) > FILE_LIMIT:
        issues.append((FILE_LIMIT + 1, "max-lines"))
    _visit(tree, 0, issues)
    for line, rule in issues:
        print(f"{path}:{line} {rule}", file=sys.stderr)
    return len(issues)


def _typescript(paths: list[Path]) -> int:
    if not paths:
        return 0
    config = {
        "files": [str(path.resolve()) for path in paths],
        "limits": {
            "max-lines": FILE_LIMIT,
            "max-lines-per-function": FUNCTION_LIMIT,
            "max-depth": DEPTH_LIMIT,
        },
    }
    # macOS 上同步读长管道可能在清单传完前报 EAGAIN。先完整写入，再从头只读本轮清单。
    with TemporaryFile() as manifest:
        manifest.write(json.dumps(config).encode("utf-8"))
        manifest.seek(0)
        result = subprocess.run(
            ["node", "--input-type=module", "--eval", ESLINT],
            cwd=WEB,
            stdin=manifest,
            text=True,
            capture_output=True,
            timeout=TIMEOUT,
            check=False,
        )
    if result.returncode:
        for path in paths:
            if result.stderr.startswith(f"{path.resolve()}:"):
                raise ValueError(f"无法解析 {path}")
        raise ValueError("请检查本地 Node、ESLint 依赖和三项体量规则配置")
    issues = json.loads(result.stdout)
    for filename, line, rule in issues:
        print(f"{Path(filename).relative_to(Path.cwd())}:{line} {rule}", file=sys.stderr)
    return len(issues)


def main() -> int:
    """无参数。通过返回 0，超限返回 1，检查工具或源码异常返回 2，无业务异常。"""
    try:
        sources = _sources()
        ts = [path for path in sources if path.suffix in TS_SUFFIXES]
        count = sum(_python(path) for path in sources if path.suffix == ".py")
        count += _typescript(ts)
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as error:
        print(f"体量检查未完成 {error}", file=sys.stderr)
        return INPUT_ERROR
    if count:
        return VIOLATION
    print(f"Size limits OK ({len(sources) - len(ts)} Python, {len(ts)} TypeScript)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
