# 用已核验的离线材料构建 M2 文档镜像。不调用 P3 入口，不读取任何业务样本。
# 只暂存依赖、模型和固定脚本，不接收凭据，不联网安装或运行包脚本。
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from scripts.dev.m0.runtime import tree_hash

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "scripts/dev/m0"
PREPARED = {
    "rapid": "1a0136a05157a177a5498ebf50ea2c647e4defd0ba1f86c12ae72e342258b34c",
    "paddle": "43ffe01657046830c1fbd0e79c5b56026b59d51458e4629dcbaae07d180ec6ee",
}
BASE = {
    "api": "8598dc27c9affbde3ddcf56f4dce8dc1aa06704f0da9aed0b10a511685684386",
    "documents": "91fe92d9d13222eb5607add785cb888ab057b15ce34e6c7b6b4f4e1c3755ec50",
}
TAG = "bid-m2-documents-"
ENV = {"PATH": os.environ["PATH"], "HOME": str(Path.home())}


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _verify(source: Path, engine: str) -> None:
    manifest = source / "manifest.json"
    if _digest(manifest) != PREPARED[engine]:
        raise ValueError("OCR 版本清单不符。")
    spec = json.loads(manifest.read_bytes())
    if tree_hash(source / "site") != spec["site_sha256"]:
        raise ValueError("离线运行包不符。")
    if (
        _digest(source / "pypi.json") != spec["release_sha256"]
        or _digest(source / "requirements.lock") != spec["lock_sha256"]
    ):
        raise ValueError("发行记录或版本锁不符。")
    files = {
        str(path.relative_to(source / "models")): _digest(path)
        for path in (source / "models").rglob("*")
        if path.is_file()
    }
    if files != spec["models"]:
        raise ValueError("模型校验失败。")


def _bases() -> None:
    host = subprocess.check_output(
        [
            "docker",
            "--context=default",
            "context",
            "inspect",
            "--format",
            "{{.Endpoints.docker.Host}}",
        ],
        env=ENV,
        text=True,
    )
    if not host.startswith("unix://"):
        raise ValueError("仅支持本机 Docker。")
    for name, expected in BASE.items():
        actual = subprocess.check_output(
            [
                "docker",
                "--context=default",
                "image",
                "inspect",
                "--format",
                "{{.Id}}",
                f"m0-{name}-682e:0.1.0",
            ],
            env=ENV,
            text=True,
        )
        if actual.strip() != "sha256:" + expected:
            raise ValueError("本地镜像与锁定版本不符。")


def _stage(context: Path, source: Path, gl: Path, engine: str) -> None:
    dest = context / "approved/ocr"
    dest.mkdir(parents=True)
    for name in ("site", "models"):
        shutil.copytree(source / name, dest / name, symlinks=True)
    for name in ("pypi.json", "requirements.lock", "manifest.json"):
        shutil.copyfile(source / name, dest / name)
    if any(p.is_symlink() for p in dest.rglob("*")):
        raise ValueError("离线包不能引用外部路径。")
    _verify(dest, engine)
    (context / "approved/gl").mkdir()
    for package in ("libgl1", "libglx0", "libglvnd0"):
        name = package + "_1.6.0-1_arm64.deb"
        shutil.copyfile(gl / name, context / "approved/gl" / name)
    for name in ("runtime.py", "documents.py", "ocr.py"):
        shutil.copyfile(SOURCE / name, context / name)
    for name in ("worker.py", "render.py"):
        shutil.copyfile(ROOT / "apps/api/clients/documents" / name, context / name)
    dockerfile = (SOURCE / "Dockerfile").read_text()
    (context / "Dockerfile").write_text(dockerfile + "\nCOPY worker.py render.py /opt/\n")


def prepare(source: Path, gl: Path, engine: str) -> str:
    """按指定本地材料和引擎生成隔离镜像标签，缺前置或离线检查失败抛异常。"""
    _bases()
    tag = TAG + engine + ":1"
    with tempfile.TemporaryDirectory(prefix="bid-local-docs-") as folder:
        _stage(Path(folder), source, gl, engine)
        subprocess.run(
            [
                "docker",
                "--context=default",
                "buildx",
                "build",
                "--builder=default",
                "--platform=linux/arm64",
                "--pull=false",
                "--network=none",
                "--target=documents",
                "--load",
                "--tag",
                tag,
                folder,
            ],
            env=ENV,
            check=True,
            timeout=360,
        )
    return tag


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--gl", type=Path, required=True)
    parser.add_argument("--engine", choices=PREPARED, default="rapid")
    args = parser.parse_args()
    print(prepare(args.source, args.gl, args.engine))
