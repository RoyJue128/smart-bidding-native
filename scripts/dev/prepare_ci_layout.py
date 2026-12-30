# GitHub 托管机没有本机 M3 镜像。只为默认回归准备真实 Office 转换与原页光栅化。
# 构建上下文限于锁定的 PyMuPDF 和两个转换模块，不带原件、凭据或宿主虚拟环境。
import os
import platform
import shutil
import subprocess
import sysconfig
import tempfile
from pathlib import Path

from scripts.dev.prepare_documents import ENV, ROOT
from scripts.dev.prepare_tenders import DOCKER, TAG

DOCUMENTS = ROOT / "apps/api/clients/documents"


def _build(site: Path, tag: str) -> None:
    # 复用原 Dockerfile 安装锁版 Office 和字体。此后的解释器装配和实际转换均禁网。
    with tempfile.TemporaryDirectory(prefix="bid-ci-layout-") as folder:
        context = Path(folder)
        shutil.copytree(site / "pymupdf", context / "pymupdf", symlinks=True)
        for name in ("worker.py", "render.py"):
            shutil.copyfile(DOCUMENTS / name, context / name)
        (context / "Dockerfile").write_text(
            (DOCUMENTS / "Dockerfile").read_text()
            + "\nUSER 0\nRUN --network=none python -m venv --without-pip /work/apps/api/.venv\n"
            "USER 65532:65532\nCOPY pymupdf/ /opt/tender/pymupdf/\nCOPY worker.py render.py /opt/\n"
        )
        subprocess.run(
            [
                *DOCKER,
                "buildx",
                "build",
                "--builder=default",
                "--platform=linux/amd64",
                "--pull=false",
                "--load",
                "--tag",
                tag,
                folder,
            ],
            env=ENV,
            check=True,
            timeout=900,
        )


def prepare() -> None:
    """只在一次性托管作业使用本机 Docker，不覆盖现有镜像。准备失败即终止。"""
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or platform.system() != "Linux":
        raise RuntimeError("排版回归镜像仅供 GitHub 托管 Linux 作业")
    if platform.machine() != "x86_64":
        raise RuntimeError("排版回归镜像需要 Linux x86_64 依赖")
    endpoint = subprocess.check_output(
        [*DOCKER, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        env=ENV,
        timeout=10,
    )
    if not endpoint.startswith(b"unix://"):
        raise RuntimeError("只允许本机 Docker")
    if not subprocess.check_output([*DOCKER, "image", "ls", "-q", TAG], env=ENV, timeout=10):
        _build(Path(sysconfig.get_path("platlib")), TAG)


if __name__ == "__main__":
    prepare()
