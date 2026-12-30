"""共用头部规则与真实的 Git 钩子入口。"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/gates"))

import document_status  # noqa: E402
import rules  # noqa: E402
from gitutil import parse_name_status  # noqa: E402


class DocumentStatusTest(unittest.TestCase):
    def test_templates_and_stages(self):
        for stage, path in (("intent", "intent/demo.md"), ("spec", "specs/demo.spec.md"),
                            ("plan", "plans/demo.plan.md")):
            text = (ROOT / Path(path).parent / "TEMPLATE.md").read_text()
            self.assertEqual(document_status.stage(path), stage)
            self.assertEqual(document_status.status(text), "草稿")
            for state in ("待审批", "草稿", "已批准", "已撤销", "待审批中", ""):
                content = text.replace("状态：草稿", f"状态：{state}", 1)
                errors = rules.check_document_status(f"{stage}/demo", [("A", path, None)], lambda p: content)
                self.assertEqual(bool(errors), state not in ("待审批", "已批准"), (stage, state))

    def test_read_header_only(self):
        for state in ("草稿", "待审批", "已批准"):
            header = f"\ufeff# 状态：草稿\r\n源自 intent：intent/demo.md\r\n作者：S2 | 状态 : {state}  ｜日期：今天"
            body = "\r\n\r\n## 示例\r\n作者：S3｜状态：待审批\r\n状态：草稿"
            self.assertEqual(document_status.status(header + body), state)
        self.assertEqual(document_status.status("状态：已批准"), "已批准")

    def test_missing_ambiguous_or_body_status(self):
        for text in ("", "# 标题\n\n状态：待审批", "作者：S1\n## 问题\n状态：待审批",
                     "作者：S1｜状态：草稿｜状态：待审批", "状态：待审批\n状态：待审批",
                     "作者：S1｜任务状态：待审批", "作者：S1\n```\n状态：待审批\n```",
                     "状态：草稿中", "状态：已批准｜状态：待审批", "<!-- 状态：待审批 -->"):
            self.assertTrue(rules.check_document_status("intent/demo", [("M", "intent/demo.md", None)],
                                                        lambda p: text))

    def test_architecture_on_delivery_and_maintenance(self):
        path = "plans/demo.architecture.md"
        self.assertEqual(document_status.stage(path), "plan")
        for branch, kind in (("plan/demo", "A"), ("feat/demo", "M"), ("fix/demo", "M"), ("gov/update", "M")):
            self.assertEqual(rules.check_scope(branch, [path]), [])
            for state in ("待审批", "已批准", "草稿", "已批准中", "", None):
                header = "作者：S3｜审批：项目负责人"
                if state is not None:
                    header += f"｜状态：{state}"
                text = f"# Architecture: 示例\n{header}\n\n## 示例\n状态：已批准"
                errors = rules.check_document_status(branch, [(kind, path, None)], lambda p: text)
                self.assertEqual(bool(errors), state not in ("待审批", "已批准"), (branch, state))
        self.assertTrue(rules.check_scope("spec/demo", [path]))
        self.assertTrue(rules.check_chain("plan/demo", [path], lambda p: True, lambda p: "specs/demo.spec.md"))
        self.assertEqual(rules.check_document_status("feat/demo", [("D", path, None)], self.fail), [])

    def test_scope_and_rename(self):
        for path in ("intent/TEMPLATE.md", "specs/TEMPLATE.md", "plans/TEMPLATE.md", "intent/README.md",
                     "plans/docs/demo.architecture.md", "plans/notes.md", "specs/demo.md", "intent/docs/demo.md",
                     "specs/prototypes/a.spec.md", "apps/foo.md"):
            self.assertIsNone(document_status.stage(path))
        diff = parse_name_status("R100\0plans/old.plan.md\0plans/新\t文件.plan.md\0D\0plans/old2.plan.md\0")
        seen = []
        self.assertTrue(rules.check_document_status("plan/demo", diff, seen.append))
        self.assertEqual(seen, ["plans/新\t文件.plan.md"])
        for branch in ("gov/demo", "feat/demo", "spec/demo", "intent/demo"):
            self.assertEqual(rules.check_document_status(branch, diff, self.fail), [])
        self.assertTrue(rules.check_document_status("plan/demo", [("D", "plans/demo.plan.md", None)], self.fail))


class HookTest(unittest.TestCase):
    def run_git(self, *args, ok=True):
        result = subprocess.run(["git", *args], cwd=self.repo, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def check_pr(self, branch, ok=True):
        result = subprocess.run([sys.executable, ROOT / "scripts/gates/check_pr.py",
                                 "--base", "main", "--head", "HEAD", "--branch", branch],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.run_git("init", "-q", "-b", "main")
        self.run_git("config", "user.email", "test@example.com")
        self.run_git("config", "user.name", "test")
        (self.repo / "AGENTS.md").touch()
        (self.repo / "intent").mkdir()
        (self.repo / "intent/old.md").write_text("状态：已批准")
        (self.repo / "specs").mkdir()
        (self.repo / "specs/demo.spec.md").write_text("状态：已批准")
        (self.repo / "plans").mkdir()
        (self.repo / "plans/old.plan.md").write_text("状态：已批准")
        self.arch = self.repo / "plans/old.architecture.md"
        self.arch.write_text("状态：已批准")
        self.run_git("add", ".")
        self.run_git("commit", "-qm", "base")
        # 模拟新门禁启用前已在开发分支提交、但尚未推送的架构草稿。
        self.run_git("switch", "-qc", "feat/old")
        self.arch.write_text("状态：草稿")
        self.run_git("commit", "-qam", "old draft")
        self.run_git("switch", "-q", "main")
        (self.repo / "scripts").symlink_to(ROOT / "scripts")
        self.run_git("config", "core.hooksPath", str(ROOT / ".githooks"))
        self.run_git("switch", "-qc", "intent/demo")
        self.doc = self.repo / "intent/demo.md"

    def test_precommit_reads_index_not_disk(self):
        self.doc.write_text("状态：草稿")
        self.run_git("add", "intent/demo.md")
        self.doc.write_text("状态：待审批")
        self.assertIn("待审批", self.run_git("commit", "-qm", "draft", ok=False))
        self.run_git("add", "intent/demo.md")
        self.doc.write_text("状态：草稿")
        self.run_git("commit", "-qm", "ready")
        self.assertEqual(self.run_git("show", "HEAD:intent/demo.md"), "状态：待审批")

    def test_plan_and_architecture_approved_in_same_pr(self):
        self.run_git("switch", "-qc", "plan/demo")
        self.run_git("init", "--bare", "-q", "remote.git")
        plan = self.repo / "plans/demo.plan.md"
        arch = self.repo / "plans/demo.architecture.md"
        for state in ("待审批", "已批准"):
            plan.write_text(f"# Plan: 示例（源自 specs/demo.spec.md）\n作者：S3｜状态：{state}")
            arch.write_text(f"# Architecture: 示例\n作者：S3｜状态：{state}")
            self.run_git("add", "plans")
            self.run_git("commit", "-qm", state)
            self.run_git("push", "remote.git", "plan/demo")
            self.check_pr("plan/demo")

    def test_architecture_checked_on_feature_branch(self):
        self.run_git("switch", "-q", "feat/old")
        self.run_git("init", "--bare", "-q", "remote.git")
        self.assertIn("old.architecture.md", self.run_git("push", "remote.git", "feat/old", ok=False))
        self.assertIn("old.architecture.md", self.check_pr("feat/old", ok=False))
        self.arch.write_text("# Architecture: 修改\n\n状态：已批准")
        self.assertIn("old.architecture.md", self.run_git("commit", "-qam", "no header", ok=False))
        self.arch.write_text("# Architecture: 修改\n状态：已批准")
        self.run_git("commit", "-qam", "approved")
        self.run_git("push", "remote.git", "feat/old")
        self.check_pr("feat/old")

    def test_push_checks_outgoing_sha_and_destination(self):
        self.run_git("switch", "-qc", "gov/history")
        self.doc.write_text("状态：草稿")
        self.run_git("add", "intent/demo.md")
        self.run_git("commit", "-qm", "old draft")
        old = self.run_git("rev-parse", "HEAD").strip()
        self.doc.write_text("状态：待审批")
        self.run_git("commit", "-qam", "ready")
        new = self.run_git("rev-parse", "HEAD").strip()
        self.run_git("init", "--bare", "-q", "remote.git")
        self.assertIn("待审批", self.run_git("push", "remote.git", f"{old}:refs/heads/intent/demo", ok=False))
        self.run_git("push", "remote.git", f"{new}:refs/heads/intent/demo")
        self.run_git("branch", "intent/older", old)
        self.assertIn("待审批", self.run_git("push", "remote.git", "intent/older:refs/heads/other", ok=False))
        self.run_git("push", "remote.git", ":refs/heads/intent/demo")
        # 直接喂入钩子，绝不发起 main 推送。
        zeros = "0" * 40
        lines = f"HEAD {new} refs/heads/gov/demo {zeros}\nHEAD {new} refs/heads/main {old}\n"
        hook = subprocess.run([ROOT / ".githooks/pre-push"], cwd=self.repo, input=lines,
                              capture_output=True, text=True)
        self.assertNotEqual(hook.returncode, 0)
        self.assertIn("禁止直接推送到 main", hook.stderr)


if __name__ == "__main__":
    unittest.main()
