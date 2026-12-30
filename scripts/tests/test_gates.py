"""门禁与接棒脚本的自测。运行：make test

测试里用到的假密钥、假手机号都在运行时拼出来，避免源码本身被门禁扫到。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts", "gates"))
sys.path.insert(0, os.path.join(ROOT, "scripts", "loop"))

import rules  # noqa: E402
import route  # noqa: E402
import secrets_scan  # noqa: E402
from gitutil import parse_name_status  # noqa: E402


class BranchAndScopeTest(unittest.TestCase):
    def test_unknown_prefix_rejected(self):
        self.assertTrue(rules.check_scope("hotfix/x1", ["apps/a.py"]))
        self.assertTrue(rules.check_scope("feature-x", ["apps/a.py"]))

    def test_bad_slug_rejected(self):
        self.assertTrue(rules.check_scope("intent/Bid_Check", ["intent/Bid_Check.md"]))

    def test_intent_branch_only_intent_dir(self):
        self.assertEqual(rules.check_scope("intent/bid-check", ["intent/bid-check.md"]), [])
        self.assertTrue(rules.check_scope("intent/bid-check", ["specs/bid-check.spec.md"]))
        self.assertTrue(rules.check_scope("intent/bid-check", ["apps/api/main.py"]))

    def test_templates_are_protected(self):
        self.assertTrue(rules.check_scope("intent/bid-check", ["intent/TEMPLATE.md"]))

    def test_feat_cannot_touch_gates_or_other_stages(self):
        self.assertEqual(rules.check_scope("feat/bid-check", ["apps/api/main.py", "plans/bid-check.plan.md",
                                                              "Makefile", "AGENTS.md"]), [])
        for bad in (".githooks/pre-commit", "scripts/gates/rules.py", ".github/workflows/ci.yml",
                    "REVIEW.md", ".agents/skills/x/SKILL.md", "specs/bid-check.spec.md", "sample_data/a.json"):
            self.assertTrue(rules.check_scope("feat/bid-check", [bad]), bad)

    def test_gov_branch_can_touch_protected(self):
        self.assertEqual(rules.check_scope("gov/tune-review", ["REVIEW.md", ".githooks/pre-commit"]), [])

    def test_ops_branch_scope(self):
        self.assertEqual(rules.check_scope("ops/prod-deploy", ["scripts/deploy/deploy-prod.sh", "bands.yaml"]), [])
        self.assertTrue(rules.check_scope("ops/prod-deploy", ["apps/api/main.py"]))


class FixLockTest(unittest.TestCase):
    def test_adding_test_allowed(self):
        self.assertEqual(rules.check_fix_lock("fix/null-score", [("A", "tests/test_score.py", None)]), [])

    def test_modify_delete_rename_test_blocked(self):
        for row in (("M", "tests/test_score.py", None), ("D", "apps/web/src/a.test.ts", None),
                    ("R100", "tests/new_name.py", "tests/test_score.py")):
            self.assertTrue(rules.check_fix_lock("fix/null-score", [row]), row)

    def test_modify_business_code_allowed(self):
        self.assertEqual(rules.check_fix_lock("fix/null-score", [("M", "apps/api/score.py", None)]), [])

    def test_feat_branch_not_locked(self):
        self.assertEqual(rules.check_fix_lock("feat/x1", [("M", "tests/test_score.py", None)]), [])


class ChainTest(unittest.TestCase):
    def test_spec_requires_intent_on_main_and_reference(self):
        errs = rules.check_chain("spec/bid-check", ["specs/bid-check.spec.md"],
                                 lambda p: False, lambda p: "源自 intent：intent/bid-check.md")
        self.assertTrue(any("intent/bid-check.md" in e for e in errs))
        ok = rules.check_chain("spec/bid-check", ["specs/bid-check.spec.md"],
                               lambda p: p == "intent/bid-check.md", lambda p: "源自 intent：intent/bid-check.md")
        self.assertEqual(ok, [])
        no_ref = rules.check_chain("spec/bid-check", ["specs/bid-check.spec.md"],
                                   lambda p: True, lambda p: "没有写来源")
        self.assertTrue(no_ref)

    def test_feat_requires_approved_plan(self):
        self.assertTrue(rules.check_chain("feat/bid-check", ["apps/api/a.py"], lambda p: False, lambda p: None))
        self.assertEqual(rules.check_chain("feat/bid-check", ["apps/api/a.py"],
                                           lambda p: p == "plans/bid-check.plan.md", lambda p: None), [])

    def test_plan_requires_spec(self):
        self.assertTrue(rules.check_chain("plan/bid-check", ["plans/bid-check.plan.md"],
                                          lambda p: False, lambda p: "specs/bid-check.spec.md"))


class SecretsTest(unittest.TestCase):
    def test_secret_patterns(self):
        fake_key = "sk-" + "a1B2" * 6
        fake_ali = "LTAI" + "x9Y8z7W6v5U4"
        self.assertTrue(secrets_scan.check_added_lines([("apps/a.py", f"KEY='{fake_key}'")]))
        self.assertTrue(secrets_scan.check_added_lines([("apps/a.py", f"id={fake_ali}")]))

    def test_phone_and_email(self):
        phone = "138" + "00001234"
        self.assertTrue(secrets_scan.check_added_lines([("intent/a.md", f"电话 {phone}")]))
        self.assertEqual(secrets_scan.check_added_lines([("intent/a.md", "电话 138****0000")]), [])
        self.assertTrue(secrets_scan.check_added_lines([("intent/a.md", "联系 zhang" + "@corp.cn")]))
        self.assertEqual(secrets_scan.check_added_lines([("intent/a.md", "联系 demo@example.com")]), [])

    def test_env_files(self):
        self.assertTrue(secrets_scan.check_files([".env", "apps/api/.env.local", "deploy/id_rsa"]))
        self.assertEqual(secrets_scan.check_files([".env.example"]), [])

    def test_parse_diff(self):
        diff = "diff --git a/x b/x\n+++ b/apps/x.py\n@@ -0,0 +1 @@\n+hello\n"
        self.assertEqual(secrets_scan.parse_unified_diff(diff), [("apps/x.py", "hello")])

    def test_parse_name_status(self):
        rows = parse_name_status("M\ta.py\nR100\told.py\tnew.py\n")
        self.assertEqual(rows, [("M", "a.py", None), ("R100", "new.py", "old.py")])


class RouteTest(unittest.TestCase):
    def assert_primary(self, result, bot, action):
        self.assertEqual(result["next_bot"], bot)
        self.assertEqual(result["action"], action)
        self.assertEqual(result["tasks"][0], {
            "bot": bot, "action": action, "instruction": result["instruction"],
        })

    def test_plan_merged_runs_build_and_eval_in_parallel(self):
        result = route.route("plan/bid-check", "merged")
        self.assertEqual(len(result["tasks"]), 2)
        self.assert_primary(result, route.S3, "build")
        build, evaluation = result["tasks"]
        for phrase in ("feat/bid-check", "按里程碑", "本地跑通", "make lint", "make test"):
            self.assertIn(phrase, build["instruction"])
        self.assertEqual(set(evaluation), {"bot", "action", "instruction"})
        self.assertEqual((evaluation["bot"], evaluation["action"]), (route.S4, "eval"))
        for phrase in ("eval/bid-check", "并行", "提前", "已批准", "specs/bid-check.spec.md",
                       "plans/bid-check.architecture.md", "plans/bid-check.plan.md", "黑盒测试用例", "离线评测集"):
            self.assertIn(phrase, evaluation["instruction"])

    def test_feat_merged_only_verifies_locally(self):
        result = route.route("feat/bid-check", "merged")
        self.assertEqual(len(result["tasks"]), 1)
        self.assert_primary(result, route.S4, "verify")
        self.assertEqual(result["instruction"], (
            "feat/bid-check 已合入 main。此阶段仅在本地验证与回归，不得提前部署阿里云。"
            "只有完整版本在本地跑通、项目负责人亲自试用通过后，才由 S0-项目总管PMO 通知 "
            "S5-评审与发布官准备阿里云预发部署。生产上线仍须项目负责人授权。"
        ))

    def test_fix_merged_only_verifies_locally_and_adds_regression_eval(self):
        result = route.route("fix/bid-check", "merged")
        self.assertEqual(len(result["tasks"]), 1)
        self.assert_primary(result, route.S4, "verify")
        self.assertNotIn(route.S5, [t["bot"] for t in result["tasks"]])
        self.assertEqual(result["instruction"], (
            "fix/bid-check 已合入 main。此阶段仅在本地回归验证并把该问题补成一条永久回归评测，不得提前部署阿里云。"
            "只有完整版本在本地跑通、项目负责人亲自试用通过后，才由 S0-项目总管PMO 通知 "
            "S5-评审与发布官准备阿里云预发部署。生产上线仍须项目负责人授权。"
        ))

    def test_serial_handoffs_keep_original_assignment(self):
        for branch, event, bot, action, phrase in (
            ("intent/bid-check", "merged", route.S2, "spec", "specs/bid-check.spec.md"),
            ("spec/bid-check", "merged", route.S3, "plan", "plans/bid-check.plan.md"),
            ("feat/bid-check", "opened", route.S4, "verify", "只报告不改代码"),
            ("fix/bid-check", "opened", route.S4, "verify", "会失败的复现测试"),
        ):
            with self.subTest(branch=branch, event=event):
                result = route.route(branch, event)
                self.assertEqual(len(result["tasks"]), 1)
                self.assert_primary(result, bot, action)
                self.assertIn(phrase, result["instruction"])

    def test_unmatched_events_have_no_tasks(self):
        for branch, event, slug in (("gov/x1", "merged", "x1"), ("plan/x1", "opened", "x1"),
                                    ("eval/x1", "merged", "x1"), ("main", "merged", None)):
            with self.subTest(branch=branch, event=event):
                self.assertEqual(route.route(branch, event), {
                    "branch": branch, "event": event, "slug": slug, "tasks": [],
                    "next_bot": None, "action": None, "instruction": "这个事件不需要自动接棒。",
                })

    def test_cli_emits_route_json(self):
        output = subprocess.check_output(
            [sys.executable, route.__file__, "--branch", "plan/demo-v2", "--event", "merged"], text=True,
        )
        result = json.loads(output)
        self.assertEqual(result, route.route("plan/demo-v2", "merged"))
        self.assertEqual((result["branch"], result["event"], result["slug"]), ("plan/demo-v2", "merged", "demo-v2"))
        self.assertIn("feat/demo-v2", result["tasks"][0]["instruction"])
        self.assertIn("eval/demo-v2", result["tasks"][1]["instruction"])


class ProductionGateTest(unittest.TestCase):
    def _repo(self, tmp):
        def run(*a):
            subprocess.run(a, cwd=tmp, check=True, capture_output=True)
        run("git", "init", "-q", "-b", "main")
        run("git", "config", "user.email", "t@example.com")
        run("git", "config", "user.name", "t")
        with open(os.path.join(tmp, "a.txt"), "w") as f:
            f.write("x")
        run("git", "add", ".")
        run("git", "commit", "-q", "-m", "init")
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp, capture_output=True, text=True).stdout.strip()

    def _gate(self, tmp, approval):
        env = dict(os.environ)
        env.pop("RELEASE_APPROVAL", None)
        if approval is not None:
            env["RELEASE_APPROVAL"] = approval
        return subprocess.run(["bash", os.path.join(ROOT, "scripts", "gates", "production-gate.sh")],
                              cwd=tmp, env=env, capture_output=True, text=True).returncode

    def test_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            sha = self._repo(tmp)
            self.assertEqual(self._gate(tmp, None), 2)
            self.assertEqual(self._gate(tmp, "owner-approved:deadbeef"), 2)
            self.assertEqual(self._gate(tmp, f"owner-approved:{sha}"), 0)
            subprocess.run(["git", "switch", "-q", "-c", "feat/x1"], cwd=tmp, check=True)
            self.assertEqual(self._gate(tmp, f"owner-approved:{sha}"), 2)


if __name__ == "__main__":
    unittest.main()
