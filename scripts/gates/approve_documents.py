"""仅供合并后工作流在空仓库运行。只读 Git 对象，绝不检出合并内容。"""
from __future__ import annotations

import json
import os
import subprocess

import document_status


def git(*args: str, data: bytes = b"") -> bytes:
    return subprocess.check_output(["git", "--literal-pathspecs", *args], input=data)


def merged_pr() -> dict:
    """关联列表不含 changed_files，读取 PR 详情并再次核对写入范围。"""
    repo = os.environ["GITHUB_REPOSITORY"]
    number = int(os.environ["PR_NUMBER"])
    pr = json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/pulls/{number}"]))
    if (pr["number"] != number or pr["merged"] is not True or pr["base"]["ref"] != "main"
            or pr["base"]["repo"]["full_name"] != repo or pr["merge_commit_sha"] != os.environ["MERGE_SHA"]):
        raise RuntimeError("PR 详情与本次 main 合并不符，拒绝更新状态")
    return pr


def changed_documents(pr: dict) -> list[str]:
    number = int(pr["number"])
    url = f"repos/{os.environ['GITHUB_REPOSITORY']}/pulls/{number}/files?per_page=100"
    pages = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", url]))
    files = [item for page in pages for item in page]
    if len(files) != pr["changed_files"]:
        raise RuntimeError("PR 文件清单不完整（接口最多 3000 个文件），请项目负责人核对")
    # 重命名只取新路径。路径始终作为数据，绝不写入 shell 或日志。
    return [f["filename"] for f in files
            if f["status"] != "removed" and document_status.stage(f["filename"])]


def updated_tree(tip: str, merge: str, paths: list[str]) -> str:
    git("read-tree", tip)
    for path in paths:
        entry = git("ls-tree", "-z", merge, "--", path)
        if not entry.startswith((b"100644 blob ", b"100755 blob ")):
            continue  # 已删除、符号链接或非普通文件
        if entry != git("ls-tree", "-z", tip, "--", path):
            print("跳过合并后已被修改或删除的制品，交给后续 PR 处理。")
            continue
        mode, _, oid = entry.partition(b"\t")[0].decode().split()
        text = git("cat-file", "blob", oid).decode("utf-8")
        new = document_status.approve(text)
        if new != text:
            blob = git("hash-object", "-w", "--stdin", data=new.encode()).decode().strip()
            git("update-index", "--cacheinfo", mode, blob, path)
    return git("write-tree").decode().strip()


def publish(number: int, merge: str, paths: list[str]) -> str:
    branch = f"gov/approve-pr-{number}"
    ref = f"refs/heads/{branch}"
    for _ in range(3):
        git("fetch", "--no-tags", "origin", "main")
        tip = git("rev-parse", "origin/main").decode().strip()
        tree = updated_tree(tip, merge, paths)
        if tree == git("rev-parse", f"{tip}^{{tree}}").decode().strip():
            return "没有需要更新的制品，未创建提交。"
        refs = {row.split()[1]: row.split()[0] for row in
                git("ls-remote", "origin", "refs/heads/main", ref).decode().splitlines()}
        if refs["refs/heads/main"] != tip:
            continue  # 生成树期间 main 前进，基于最新提交重新计算
        if ref in refs:
            # 重跑时复用完全相同的补丁，切勿覆盖或推荐合并别人的改动。
            git("fetch", "--no-tags", "origin", ref)
            base = git("merge-base", tip, "FETCH_HEAD").decode().strip()
            diff = ("diff", "--raw", "-z", "--no-abbrev", "--no-renames")
            if git(*diff, base, "FETCH_HEAD") != git(*diff, tip, tree):
                raise RuntimeError(f"{branch} 已存在且内容不同，未覆盖，请项目负责人核对")
        else:
            commit = git("-c", "user.name=github-actions[bot]",
                         "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                         "commit-tree", tree, "-p", tip, "-m", f"gov: 同步 PR #{number} 的制品审批状态")
            git("push", "origin", f"{commit.decode().strip()}:{ref}")
        repo = os.environ["GITHUB_REPOSITORY"]
        url = f"https://github.com/{repo}/compare/main...{branch}?expand=1"
        return (f"状态提交已在 `{branch}`。[查看差异并开 PR]({url})，"
                "请项目负责人加 `governance-approved` 标签，待门禁通过后审核合并。")
    raise RuntimeError("main 持续更新，请重跑工作流")


if __name__ == "__main__":
    pr = merged_pr()
    paths = changed_documents(pr)
    result = publish(int(pr["number"]), pr["merge_commit_sha"], paths) if paths else "本次未修改阶段制品。"
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(result, file=summary)
