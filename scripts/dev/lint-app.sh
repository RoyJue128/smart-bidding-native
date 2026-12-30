#!/usr/bin/env bash
# CI 在作业临时目录校验并预置工具，三个入口共享锁版检查。
# 本地检查先核验现有安装，Web 副本仅离线复用缓存，不重装当前树。
set -euo pipefail

m0_environment() {
    cd "$(dirname "${BASH_SOURCE[0]}")/../.."
    export PYTHONDONTWRITEBYTECODE=1 COREPACK_ENABLE_NETWORK=0
    if [[ "${GITHUB_ACTIONS:-}" == true && "${CI:-}" == true ]]; then
        m0_job_environment
    fi
    export npm_config_offline=true pnpm_config_verify_deps_before_run=error
    M0_PYTHON="$PWD/apps/api/.venv/bin/python"
    M0_CONFIG='apps/api/pyproject.toml'
}

m0_error() {
    printf 'M0 检查未完成，%s\n' "$1" >&2
    exit 2
}

# 工具归档只在本次作业中缓存，每个步骤重新验摘要并解包到自己的目录。
M0_BOOTSTRAP='
import base64
import hashlib
import io
import platform
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from time import monotonic

cache, prefix = map(Path, sys.argv[1:])
if sys.version_info[:2] != (3, 12):
    sys.exit("CI 需要 Python 3.12")
targets = {
    ("Linux", "x86_64"): (
        "linux-x64", "061ec3e3062115705b56b51fa9cc330ab50d34b6969387d4e4b1a50c6809acc2",
        "12/4d/163fe746b97bd1129627e8b1f943e17583ddc143eaab532d56a799a9ba5a/"
        "uv-0.11.14-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
        "379e64b236cf55f762a8308d7efe4365d5296ba29f3a4868761bc45b4e915a71",
    ),
    ("Darwin", "arm64"): (
        "darwin-arm64", "ff6e17d4874b76d272212b908cc020d6e815fba5a6c7eaaa06add725840307fd",
        "f7/ad/95fbd15b23f26f36d0cfb0ddf159b9602a1b1c0feced60a7f98385e919f1/"
        "uv-0.11.14-py3-none-macosx_11_0_arm64.whl",
        "dcdad43d52c130e3159e84ab1844e04d819d2c4a2495a687d27f80d560a3650e",
    ),
}
target = targets.get((platform.system(), platform.machine()))
if not target:
    sys.exit("未锁定本平台的 CI 工具摘要")
node_target, node_digest, wheel, uv_digest = target
pnpm_digest = base64.b64decode(
    "SEVj0wtMKtJ8tIqpT/KzAtvOvI/2vyiBbCWJiG4UbOf3bzVPO8GkOOb16XaMMCqgpvet2CMpA81M+BQmy8FNng=="
).hex()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def checked(url: str, digest: str, algorithm: str = "sha256") -> io.BytesIO:
    # 版本及摘要取自 Node SHASUMS256、PyPI wheel 和 npm dist.integrity。
    path = cache / digest
    if not path.exists():
        print("CI 校验工具归档", url.rsplit("/", 1)[1], flush=True)
        client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
        try:
            with client.open(url, timeout=90) as response:
                deadline = monotonic() + 1800
                buffer = io.BytesIO()
                while chunk := response.read1(1024 * 1024):
                    if monotonic() > deadline:
                        raise TimeoutError
                    buffer.write(chunk)
                data = buffer.getvalue()
        except OSError as error:
            sys.exit(f"CI 官方工具下载失败 ({type(error).__name__})")
    else:
        data = path.read_bytes()
    if hashlib.new(algorithm, data).hexdigest() != digest:
        sys.exit("CI 工具完整性校验失败，拒绝运行")
    if not path.exists():
        path.write_bytes(data)
    return io.BytesIO(data)


def binary(name: str, source) -> None:
    path = prefix / "bin" / name
    with path.open("xb") as destination:
        shutil.copyfileobj(source, destination)
    path.chmod(0o700)


(prefix / "bin").mkdir()
node = f"node-v24.22.3-{node_target}"
with tarfile.open(fileobj=checked(f"https://nodejs.org/dist/v24.22.3/{node}.tar.gz", node_digest)) as archive:
    binary("node", archive.extractfile(f"{node}/bin/node"))
with zipfile.ZipFile(checked(f"https://files.pythonhosted.org/packages/{wheel}", uv_digest)) as archive:
    binary("uv", archive.open("uv-0.11.14.data/scripts/uv"))
url = "https://registry.npmjs.org/pnpm/-/pnpm-11.28.5.tgz"
with tarfile.open(fileobj=checked(url, pnpm_digest, "sha512")) as archive:
    archive.extractall(prefix, filter="data")
entry = prefix / "package/bin/pnpm.cjs"
entry.chmod(0o700)
(prefix / "bin/pnpm").symlink_to(entry)
'

m0_job_environment() {
    local cache prefix python
    [[ "${RUNNER_TEMP:-}" == /* && -d "$RUNNER_TEMP" ]] || m0_error '缺少作业临时目录'
    python="$(command -v python3)" || m0_error '缺少 setup-python 提供的 Python'
    cache="$RUNNER_TEMP/smart-bidding-m0"
    mkdir -p "$cache"
    prefix="$(mktemp -d "$cache/step.XXXXXXXX")"
    "$python" -I -B -c "$M0_BOOTSTRAP" "$cache" "$prefix"
    mkdir -p "$cache/home"
    export PATH="$prefix/bin:$PATH" HOME="$cache/home" XDG_CONFIG_HOME="$prefix/config"
    export UV_CACHE_DIR="$cache/uv" pnpm_config_store_dir="$cache/store"
    export NPM_CONFIG_USERCONFIG=/dev/null npm_config_userconfig=/dev/null
    export pnpm_config_registry='https://registry.npmjs.org/' pnpm_config_verify_deps_before_run=error
    [[ "$(uv --version)" == 'uv 0.11.14'* ]] || m0_error 'uv 版本不符'
    [[ "$(node --version)" == v24.22.3 ]] || m0_error 'Node 版本不符'
    [[ "$(pnpm --version)" == 11.28.5 ]] || m0_error 'pnpm 版本不符'
    # 两个 make 步骤使用独立 shell，归档逐次复验。作业内首次才安装项目依赖。
    if [[ ! -f "$cache/ready" ]]; then
        local clean=(env -i "PATH=$PATH" "HOME=$HOME" "CI=true" "COREPACK_ENABLE_NETWORK=0")
        "${clean[@]}" "UV_CACHE_DIR=$UV_CACHE_DIR" uv --no-config --no-python-downloads sync \
            --project 'apps/api' --python "$python" --locked --no-build
        (
            cd apps/web
            "${clean[@]}" "pnpm_config_store_dir=$pnpm_config_store_dir" \
                "pnpm_config_registry=$pnpm_config_registry" NPM_CONFIG_USERCONFIG=/dev/null \
                npm_config_userconfig=/dev/null pnpm install --frozen-lockfile --ignore-scripts
        )
        touch "$cache/ready"
    fi
}

m0_require_api() {
    command -v uv >/dev/null || m0_error '缺少 uv'
    [[ -x "$M0_PYTHON" ]] || m0_error '缺少 apps/api/.venv 中的 Python'
    [[ -s "$M0_CONFIG" && -s apps/api/uv.lock ]] || m0_error '缺少 Python 配置或依赖锁'
    [[ -z "${PYTHONOPTIMIZE:-}" ]] || m0_error '请启用 Python 断言'
    "$M0_PYTHON" -B -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' \
        || m0_error '需使用 Python 3.12'
    uv --no-config --offline --no-python-downloads sync --project 'apps/api' --locked --check --no-build
}

m0_require_web() (
    cd apps/web
    command -v node >/dev/null || m0_error '缺少 Node.js'
    command -v pnpm >/dev/null || m0_error '缺少 pnpm'
    [[ "$(node --version)" == v24.22.3 ]] || m0_error '需使用 Node.js 24.22.3'
    [[ "$(pnpm --version)" == 11.28.5 ]] || m0_error '需使用 pnpm 11.28.5'
    [[ -s pnpm-lock.yaml && -s harness.lock ]] || m0_error '缺少 Web 依赖锁'
    cmp -s pnpm-lock.yaml node_modules/.pnpm/lock.yaml || m0_error '安装记录与 pnpm 锁不一致'
    local tool
    for tool in openapi-typescript prettier eslint tsc tsx; do
        [[ -x "node_modules/.bin/$tool" ]] || m0_error "缺少本地工具 $tool"
    done
    node -e '
const fs = require("node:fs")
const manifest = require("./package.json")
const lock = JSON.parse(fs.readFileSync("harness.lock", "utf8"))
const direct = require("yaml").parse(fs.readFileSync("pnpm-lock.yaml", "utf8")).importers["."]
if (lock.commit !== "29eacede0b60be1d4943f53ab40854d55a207ffd" ||
    lock.version !== "0.4.0-rc.2" || manifest.packageManager !== "pnpm@11.28.5") {
  throw Error("底座或包管理器锁版不符")
}
for (const group of ["dependencies", "devDependencies"]) {
  for (const [name, version] of Object.entries(manifest[group])) {
    const installed = require("./node_modules/" + name + "/package.json")
    if (direct[group][name]?.specifier !== version || installed.version !== version) {
      throw Error("直接依赖与锁定版本不符")
    }
  }
}
'
)

# 临时构建不能复用指向其他目录的 pnpm 工作区状态。
# 新目录只使用冻结锁与本机缓存，缓存不完整或年龄策略未通过均保留错误。
m0_stage_web() {
    "$M0_PYTHON" -B -c '
import shutil
import sys
from pathlib import Path

target = Path(sys.argv[1])
web = Path("apps/web")
files = [Path("apps/contracts/openapi.json"), Path("apps/contracts/workbench.json")]
files.extend(web / name for name in (
    "package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "harness.lock", "cordis.patch.yml", "tsconfig.json",
    "playwright.config.ts", "eslint.config.mjs", "prettier.config.mjs",
))
files.extend((web / "src").rglob("*.ts"))
styles = web / "src/ui"
if not (styles / "theme.css").is_file():
    sys.exit("缺少工作台主题入口")
files.extend(styles.glob("*.css"))
files.extend(Path("tests/e2e").rglob("*.ts"))
# 额外检查输入只进 lint 副本，构建和 P1 不依赖容量实验驱动或单元测试。
if sys.argv[2] == "lint":
    files.extend(Path("tests/unit").rglob("*.ts"))
    files.extend(Path("scripts/dev").rglob("*.mjs"))
    files.extend(path for path in web.glob("*.mjs") if path not in files)
    files.extend((web / "src").rglob("*.mjs"))
for source in files:
    if not source.is_file() or source.is_symlink() or any(p.is_symlink() for p in source.parents):
        sys.exit("Web 构建输入不完整")
    (target / source.parent).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target / source)
' "$1" "${2:-build}"
    (
        cd "$1/apps/web"
        pnpm install --offline --frozen-lockfile --ignore-scripts --reporter 'append-only'
    )
}

m0_web_lint() (
    if [[ "${GITHUB_ACTIONS:-}" != true || "${CI:-}" != true ]]; then
        workspace="$(mktemp -d "${TMPDIR:-/tmp}/m0-web.XXXXXXXX")"
        trap 'rm -rf -- "$workspace"' EXIT
        m0_stage_web "$workspace" lint
        cd "$workspace"
    fi
    # ESLint 从仓库根匹配 Web 包外的用例和驱动，工具仍来自锁定的 Web 安装。
    local external=('tests/e2e/**/*.ts' 'tests/unit/**/*.ts' 'scripts/dev/**/*.mjs')
    apps/web/node_modules/.bin/eslint --config 'apps/web/eslint.config.mjs' \
        --max-warnings 0 --no-inline-config 'apps/web/*.mjs' "${external[@]}"
    apps/web/node_modules/.bin/prettier --config 'apps/web/prettier.config.mjs' \
        --check 'apps/web/{*.mjs,src/**/*.mjs}' "${external[@]}"
    cd apps/web
    pnpm run lint
)

m0_lint() {
    m0_environment
    m0_require_api
    m0_require_web
    local file
    for file in scripts/dev/*.sh; do bash -n "$file"; done
    local ruff='apps/api/.venv/bin/ruff'
    [[ -x "$ruff" ]] || m0_error '缺少锁版 Ruff'
    local sources=(apps/api tests scripts/dev)
    "$ruff" format --check --no-cache --config "$M0_CONFIG" "${sources[@]}"
    "$ruff" check --no-cache --config "$M0_CONFIG" "${sources[@]}"
    "$M0_PYTHON" -B -m mypy --config-file "$M0_CONFIG" --strict --cache-dir '/dev/null' "${sources[@]}"
    "$M0_PYTHON" -B scripts/dev/check_dependencies.py
    "$M0_PYTHON" -B scripts/dev/check_limits.py
    m0_web_lint
    printf '应用静态检查完成\n'
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    m0_lint
fi
