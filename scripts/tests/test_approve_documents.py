"""在临时仓库直接跑工作流的 shell，离线模拟 gh 和 GitHub 事件。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/approve-documents.yml"


class ApprovalWorkflowTest(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo).decode()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD").strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "test/project.git"
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "test")
        self.git("config", "core.autocrlf", "false")
        for folder in ("scripts/gates", "intent", "specs", "plans"):
            (self.repo / folder).mkdir(parents=True)
        for name in ("document_status.py", "approve_documents.py"):
            shutil.copy(ROOT / "scripts/gates" / name, self.repo / "scripts/gates")
        (self.repo / "intent/old.md").write_text("状态：草稿")
        (self.repo / "intent/removed.md").write_text("状态：草稿")
        (self.repo / "intent/other.md").write_text("状态：待审批")
        self.base = self.commit()
        gh = self.root / "gh"
        gh.write_text("""#!/bin/sh
case "$1" in
  auth) test "$2" = setup-git ;;
  api) test "$2" = --paginate && test "$3" = --slurp && cat "$FILES" ;;
  *) exit 1 ;;
esac
""")
        gh.chmod(0o755)

    def workflow(self, pages, total=None, ok=True):
        event = {"pull_request": {"number": 42, "merge_commit_sha": self.merge,
                                  "changed_files": sum(map(len, pages)) if total is None else total}}
        with tempfile.TemporaryDirectory(dir=self.root) as runner:
            env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}",
                       GITHUB_SERVER_URL=self.root.as_uri(), GITHUB_REPOSITORY="test/project",
                       GITHUB_EVENT_PATH=str(self.root / "event.json"), FILES=str(self.root / "files.json"),
                       BASE_SHA=self.base, MERGE_SHA=self.merge, GITHUB_STEP_SUMMARY=f"{runner}/summary")
            Path(env["GITHUB_EVENT_PATH"]).write_text(json.dumps(event))
            Path(env["FILES"]).write_text(json.dumps(pages))
            script = textwrap.dedent(WORKFLOW.read_text().split("        run: |\n", 1)[1])
            proc = subprocess.run(["bash", "-c", script], env=env, cwd=runner, text=True, capture_output=True)
            self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
            return Path(env["GITHUB_STEP_SUMMARY"]).read_text() if ok else proc.stderr

    def test_merged_files_only_and_idempotent(self):
        (self.repo / "intent/old.md").rename(self.repo / "intent/new.md")
        (self.repo / "intent/removed.md").unlink()
        (self.repo / "scripts/gates/approve_documents.py").write_text("raise SystemExit(3)")
        (self.repo / "scripts/gates/document_status.py").write_text("raise SystemExit(4)")
        spec = "specs/[测试] $(false).spec.md"
        body = "# Spec\r\n作者：S2｜状态：待审批｜日期：今天\r\n\r\n状态：草稿"
        (self.repo / spec).write_bytes(body.encode())
        (self.repo / "plans/demo.plan.md").write_text("状态：待审批")
        (self.repo / "intent/link.md").symlink_to("other.md")
        for path in ("plans/demo.architecture.md", "intent/TEMPLATE.md", "intent/changed.md"):
            (self.repo / path).write_text("状态：草稿")
        self.merge = self.commit()
        pages = [[{"filename": "intent/new.md", "previous_filename": "intent/old.md", "status": "renamed"},
                  {"filename": "intent/removed.md", "status": "removed"}],
                 [{"filename": name, "status": "added"} for name in
                  (spec, "plans/demo.plan.md", "intent/link.md", "plans/demo.architecture.md",
                   "intent/TEMPLATE.md", "intent/changed.md")]]
        (self.repo / "intent/changed.md").write_text("状态：待审批\n\n新版")
        tip = self.commit()
        branch = "gov/approve-pr-42"
        self.assertIn(branch, self.workflow(pages))
        self.assertEqual(self.git("rev-parse", branch + "^").strip(), tip)
        files = self.git("diff", "--name-only", "-z", tip, branch).strip("\0").split("\0")
        self.assertCountEqual(files, [spec, "intent/new.md", "plans/demo.plan.md"])
        self.assertEqual(self.git("show", branch + ":" + spec), body.replace("待审批", "已批准"))
        self.assertEqual(self.git("show", branch + ":intent/new.md"), "状态：已批准")
        commit = self.git("rev-parse", branch)
        (self.repo / "unrelated").touch()
        self.commit()
        self.assertIn(branch, self.workflow(pages))
        self.assertEqual(self.git("rev-parse", branch), commit)
        self.git("merge", "-q", "--no-edit", branch)
        self.assertIn("未创建提交", self.workflow(pages))

    def test_incomplete_list_and_branch_collision_fail_closed(self):
        (self.repo / "intent/new.md").write_text("状态：待审批")
        self.merge = self.commit()
        pages = [[{"filename": "intent/new.md", "status": "added"}]]
        self.assertIn("不完整", self.workflow(pages, total=3001, ok=False))
        self.git("branch", "gov/approve-pr-42", self.base)
        self.assertIn("未覆盖", self.workflow(pages, ok=False))
        self.assertEqual(self.git("rev-parse", "gov/approve-pr-42").strip(), self.base)


if __name__ == "__main__":
    unittest.main()
