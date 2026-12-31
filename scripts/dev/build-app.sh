#!/usr/bin/env bash
# 仅从锁定依赖、指定技能和源码白名单构建 API 归档与同源 Web 资源。
# 临时目录内完成校验后逐文件发布到本地构建目录，不部署或启动测量。
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lint-app.sh"
m0_environment
m0_require_api
m0_require_web
workspace="$(mktemp -d "${TMPDIR:-/tmp}/m0-build.XXXXXXXX")"
trap 'rm -rf -- "$workspace"' EXIT
m0_stage_web "$workspace"
(cd "$workspace/apps/web" && pnpm run check:api && pnpm run typecheck && pnpm run build)

"$M0_PYTHON" -B -c '
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

api = Path("apps/api")
web = Path("apps/web")
assets = ["bootstrap", "modules", "dsh-ui", "client", "host", "login"]
bundle = [web / "dist/assets" / (name + ".js") for name in assets]
bundle.append(web / "dist/assets/theme.css")
outputs = [web / "dist/index.html", web / "dist/client.js", web / "build/guard.js", *bundle]
archive = api / "build/api.zip"
skills = (
    Path("bidding-skills/tender-clause-extract/SKILL.md"),
    Path("bidding-skills/gap-remediation-advisor/SKILL.md"),
    Path("bidding-skills/deviation-table-draft/SKILL.md"),
    Path("bidding-skills/outline-planner/SKILL.md"),
    Path("bidding-skills/section-draft-writer/SKILL.md"),
    Path("bidding-skills/consistency-and-placeholder-scan/SKILL.md"),
    Path("bidding-skills/supervisor-review-brief/SKILL.md"),
)


def copy_input(stage: Path, path: Path) -> None:
    if path.is_symlink() or not path.is_file() or any(p.is_symlink() for p in path.parents):
        sys.exit("缺失构建输入或检测到符号链接")
    (stage / path).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, stage / path)


def build_api(stage: Path) -> None:
    sources = [api / "main.py"]
    for layer in ("routers", "services", "domain", "clients", "repositories"):
        sources.extend(sorted((api / layer).rglob("*.py")))
    (stage / archive).parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(stage / archive, "w") as bundle_file:
        for path in sources:
            copy_input(stage, path)
            data = (stage / path).read_bytes()
            compile(data, str(path), "exec")
            bundle_file.writestr(ZipInfo(str(path)), data, compress_type=ZIP_DEFLATED)
        for skill in skills:
            copy_input(stage, skill)
            content = (stage / skill).read_bytes()
            if not content.strip():
                sys.exit(f"缺少技能说明 {skill}")
            bundle_file.writestr(ZipInfo(str(skill)), content, compress_type=ZIP_DEFLATED)
    with ZipFile(stage / archive) as result:
        if result.namelist() != [str(path) for path in [*sources, *skills]] or any(
            result.read(str(path)) != (stage / path).read_bytes() for path in skills
        ):
            sys.exit("本地 API 归档与技能清单不一致")
    # 只进行进程内装配，确保分发清单没有漏掉运行时模块。
    subprocess.run(
        [sys.executable, "-E", "-B", "-c", "from apps.api.main import create_app, create_workbench; create_app(); create_workbench()"],
        cwd=stage, check=True,
    )


def publish(stage: Path) -> None:
    files = [archive, *outputs]
    for path in files:
        item = stage / path
        if item.is_symlink() or not item.is_file() or item.stat().st_size == 0:
            sys.exit("构建产物缺失或为空")
        if any(parent.is_symlink() for parent in item.parents):
            sys.exit("构建输入目录不允许符号链接")
        if any(directory.is_symlink() for directory in path.parents):
            sys.exit("构建输出目录不允许符号链接")
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 不同卷之间不能直接重命名，先在目标卷准备同目录临时文件。
        with NamedTemporaryFile(dir=path.parent, delete=False) as output:
            pending = Path(output.name)
        try:
            shutil.copyfile(stage / path, pending)
            pending.chmod(0o644)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


stage = Path(sys.argv[1]).resolve()
build_api(stage)
if (stage / web / "dist/assets/client.js").read_bytes() != (stage / web / "dist/client.js").read_bytes():
    sys.exit("自定义客户端与托管资源不一致")
publish(stage)
print("已构建本地 API 归档、工具守卫、客户端与同源静态资源")
' "$workspace"
