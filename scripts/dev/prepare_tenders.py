# 在本机已锁定的 M2 RapidOCR 和 Office 镜像上叠加 M3 定位模块。
# 只从 uv 本地缓存提取锁定轮子及仓库代码。不复制原件，不拉镜像。
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.dev.prepare_documents import ENV, ROOT

BASE = "bid-m2-documents-rapid:1"
TAG = "bid-m3-tenders:1"
DOCKER = ["docker", "--context=default"]
UV = ["uv", "--no-config", "--no-python-downloads", "--offline"]
MODULES = ("worker.py", "tender_layout.py", "word_nodes.py")
PLATFORM = "aarch64-manylinux_2_36"


def _dependencies(context: Path) -> None:
    lock = context / "tender.lock"
    with lock.open("wb") as output:
        subprocess.run(
            [
                *UV,
                "export",
                "--project",
                "apps/api",
                "--locked",
                "--no-emit-project",
                "--only-group",
                "tender",
                "--format",
                "requirements-txt",
            ],
            cwd=ROOT,
            env=ENV,
            check=True,
            stdout=output,
            timeout=60,
        )
    subprocess.run(
        [
            *UV,
            "pip",
            "install",
            "--target",
            str(context / "packages"),
            "--link-mode",
            "copy",
            "--python-version",
            "3.12",
            "--python-platform",
            PLATFORM,
            "--no-build",
            "--no-deps",
            "--require-hashes",
            "-r",
            str(lock),
        ],
        cwd=ROOT,
        env=ENV,
        timeout=120,
        check=True,
    )


def _verify_base() -> None:
    endpoint = subprocess.check_output(
        [*DOCKER, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        env=ENV,
        timeout=10,
    )
    if not endpoint.startswith(b"unix://"):
        raise RuntimeError("只允许本机 Docker")
    # 重新构建的 M2 镜像可包含不同的构建时间，依据已审批的材料清单核验。
    result = subprocess.check_output(
        [
            *DOCKER,
            "run",
            "--rm",
            "--network=none",
            "--pull=never",
            "--read-only",
            "--cap-drop=ALL",
            "--user=65532:65532",
            "--entrypoint=/usr/bin/sha256sum",
            BASE,
            "/opt/ocr/manifest.json",
        ],
        env=ENV,
        timeout=15,
        text=True,
    )
    from scripts.dev.prepare_documents import PREPARED

    if result.split()[0] != PREPARED["rapid"]:
        raise RuntimeError("本机 OCR 材料不匹配")


def prepare() -> str:
    """无参数，返回构建完成的本机镜像名。缺缓存、依赖冲突或构建失败抛异常。"""
    _verify_base()
    with tempfile.TemporaryDirectory(prefix="bid-m3-") as folder:
        context = Path(folder)
        _dependencies(context)
        for name in MODULES:
            shutil.copyfile(ROOT / "apps/api/clients/documents" / name, context / name)
        (context / "Dockerfile").write_text(
            f"FROM {BASE}\nCOPY packages/ /opt/tender/\nCOPY {' '.join(MODULES)} /opt/\n"
        )
        subprocess.run(
            [
                *DOCKER,
                "buildx",
                "build",
                "--builder=default",
                "--platform=linux/arm64",
                "--pull=false",
                "--network=none",
                "--load",
                "--tag",
                TAG,
                folder,
            ],
            env=ENV,
            timeout=180,
            check=True,
        )
    return TAG


if __name__ == "__main__":
    print(prepare())
