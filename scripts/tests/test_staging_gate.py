"""预发部署前置门禁的全离线正反例测试。运行：make test

本测试仅在临时隔离 Git 仓库与离线 stub 中运行，不触碰任何云端环境或真实凭据；
合成假密钥与假手机号在运行时拼接，避免源码触发敏感信息扫描。
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from typing import Optional

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
STAGING_GATE = os.path.join(ROOT, "scripts", "gates", "staging-gate.sh")
PROD_GATE = os.path.join(ROOT, "scripts", "gates", "production-gate.sh")

sys.path.insert(0, os.path.join(ROOT, "scripts", "loop"))
import route

VALID_DIGEST = "sha256:" + ("a" * 64)
OTHER_DIGEST = "sha256:" + ("b" * 64)
FIXED_TODAY = "2026-12-30"


class StagingGateOfflineTest(unittest.TestCase):
    """覆盖 N1-N10 反例拦截与 P1-P3 全离线正例验证。"""

    def _init_repo(self, tmp: str) -> tuple[str, str]:
        """在临时目录子路径初始化干净的 main 分支仓库，返回 (仓库路径, HEAD SHA)。"""
        repo = os.path.join(tmp, "repo")
        os.makedirs(repo, exist_ok=True)

        def run(*args: str) -> None:
            subprocess.run(args, cwd=repo, check=True, capture_output=True)

        run("git", "init", "-q", "-b", "main")
        run("git", "config", "user.email", "tester@example.com")
        run("git", "config", "user.name", "tester")
        with open(os.path.join(repo, "README.txt"), "w", encoding="utf-8") as handle:
            handle.write("offline-fixture\n")
        run("git", "add", ".")
        run("git", "commit", "-q", "-m", "init")
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
        ).stdout.strip()
        return repo, sha

    def _write_record(self, path: str, sha: str, **overrides: object) -> str:
        """在仓库外写入脱敏本地试用通过记录 JSON 并返回文件路径。"""
        payload: dict[str, object] = {
            "schema_version": "1.0",
            "slug": "bid-workbench-v1",
            "commit_sha": sha,
            "image_digest": VALID_DIGEST,
            "migration_version": "20261230_0001_init",
            "accepted_at": FIXED_TODAY,
            "owner_verdict": "approved",
            "decision_ref": "orca-item:141",
            "notes": "脱敏样本离线演练通过",
        }
        payload.update(overrides)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        return path

    def _run_gate(
        self,
        cwd: str,
        record_path: Optional[str],
        approval: Optional[str],
        extra_env: Optional[dict[str, str]] = None,
    ) -> subprocess.CompletedProcess[str]:
        """运行 staging-gate.sh，返回完整子进程结果。"""
        env = dict(os.environ)
        for key in (
            "LOCAL_UAT_RECORD",
            "STAGING_APPROVAL",
            "TARGET_IMAGE_DIGEST",
            "TARGET_MIGRATION_VERSION",
            "STAGING_APPROVAL_MAX_AGE_DAYS",
        ):
            env.pop(key, None)
        if record_path is not None:
            env["LOCAL_UAT_RECORD"] = record_path
        if approval is not None:
            env["STAGING_APPROVAL"] = approval
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", STAGING_GATE, "--today", FIXED_TODAY],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
        )

    def test_n1_missing_record_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            res = self._run_gate(repo, os.path.join(tmp, "missing.json"), f"owner-local-uat-approved:{sha}")
            self.assertEqual(res.returncode, 2)
            self.assertIn("缺少项目负责人本地试用通过记录文件", res.stderr)

    def test_n2_missing_or_wrong_approval_token_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            record = self._write_record(os.path.join(tmp, "uat.json"), sha)
            for token in (None, "", "owner-local-uat-approved:" + ("0" * 40)):
                res = self._run_gate(repo, record, token)
                self.assertEqual(res.returncode, 2)
                self.assertIn("放行口令", res.stderr)

    def test_n3_commit_drift_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, old_sha = self._init_repo(tmp)
            record = self._write_record(os.path.join(tmp, "uat.json"), old_sha)
            with open(os.path.join(repo, "README.txt"), "a", encoding="utf-8") as handle:
                handle.write("new-commit\n")
            subprocess.run(["git", "commit", "-am", "drift", "-q"], cwd=repo, check=True)
            new_sha = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
            ).stdout.strip()
            res = self._run_gate(repo, record, f"owner-local-uat-approved:{new_sha}")
            self.assertEqual(res.returncode, 2)
            self.assertIn("不一致", res.stderr)

    def test_n4_image_or_migration_mismatch_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            record = self._write_record(os.path.join(tmp, "uat.json"), sha)
            bad_img = self._run_gate(
                repo, record, f"owner-local-uat-approved:{sha}", {"TARGET_IMAGE_DIGEST": OTHER_DIGEST}
            )
            self.assertEqual(bad_img.returncode, 2)
            self.assertIn("image_digest", bad_img.stderr)

            bad_mig = self._run_gate(
                repo, record, f"owner-local-uat-approved:{sha}", {"TARGET_MIGRATION_VERSION": "20261231_9999"}
            )
            self.assertEqual(bad_mig.returncode, 2)
            self.assertIn("migration_version", bad_mig.stderr)

    def test_n5_non_approved_verdict_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            for verdict in ("pending", "rejected", "", "team-passed"):
                with self.subTest(verdict=verdict):
                    record = self._write_record(os.path.join(tmp, "uat.json"), sha, owner_verdict=verdict)
                    res = self._run_gate(repo, record, f"owner-local-uat-approved:{sha}")
                    self.assertEqual(res.returncode, 2)

    def test_n6_malformed_or_expired_record_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            bad_json = os.path.join(tmp, "broken.json")
            with open(bad_json, "w", encoding="utf-8") as handle:
                handle.write("{not-valid-json")
            self.assertEqual(self._run_gate(repo, bad_json, f"owner-local-uat-approved:{sha}").returncode, 2)

            expired = self._write_record(os.path.join(tmp, "expired.json"), sha, accepted_at="2026-11-01")
            res_exp = self._run_gate(repo, expired, f"owner-local-uat-approved:{sha}")
            self.assertEqual(res_exp.returncode, 2)
            self.assertIn("已过期", res_exp.stderr)

            future = self._write_record(os.path.join(tmp, "future.json"), sha, accepted_at="2027-01-05")
            self.assertEqual(self._run_gate(repo, future, f"owner-local-uat-approved:{sha}").returncode, 2)

    def test_n7_wrong_branch_or_dirty_tree_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            record = self._write_record(os.path.join(tmp, "uat.json"), sha)
            dirty_file = os.path.join(repo, "untracked.txt")
            with open(dirty_file, "w", encoding="utf-8") as handle:
                handle.write("dirty\n")
            dirty_res = self._run_gate(repo, record, f"owner-local-uat-approved:{sha}")
            self.assertEqual(dirty_res.returncode, 2)
            self.assertIn("未提交改动", dirty_res.stderr)

            os.remove(dirty_file)
            subprocess.run(["git", "switch", "-q", "-c", "feat/bid-workbench-v1"], cwd=repo, check=True)
            branch_res = self._run_gate(repo, record, f"owner-local-uat-approved:{sha}")
            self.assertEqual(branch_res.returncode, 2)
            self.assertIn("main 分支", branch_res.stderr)

    def test_n8_secrets_or_pii_in_record_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            fake_key = "sk-" + ("Ab12" * 6)
            fake_phone = "138" + "00112233"
            for secret in (fake_key, fake_phone):
                record = self._write_record(os.path.join(tmp, "uat.json"), sha, notes=f"含敏感值 {secret}")
                res = self._run_gate(repo, record, f"owner-local-uat-approved:{sha}")
                self.assertEqual(res.returncode, 2)
                self.assertIn("脱敏扫描", res.stderr)

    def test_n9_and_p2_direct_stub_blocked_then_dry_run_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            marker = os.path.join(tmp, "deploy-ran.flag")
            stub_script = os.path.join(tmp, "deploy-staging-stub.sh")
            with open(stub_script, "w", encoding="utf-8") as handle:
                handle.write(
                    "#!/usr/bin/env bash\n"
                    "set -euo pipefail\n"
                    f'bash "{STAGING_GATE}" --today "{FIXED_TODAY}"\n'
                    f'echo "DRY_RUN_DEPLOY_OK" > "{marker}"\n'
                )
            os.chmod(stub_script, os.stat(stub_script).st_mode | stat.S_IXUSR)

            blocked = subprocess.run(["bash", stub_script], cwd=repo, capture_output=True, text=True)
            self.assertEqual(blocked.returncode, 2)
            self.assertFalse(os.path.exists(marker))

            record = self._write_record(os.path.join(tmp, "uat.json"), sha)
            env = dict(os.environ)
            env["LOCAL_UAT_RECORD"] = record
            env["STAGING_APPROVAL"] = f"owner-local-uat-approved:{sha}"
            env["TARGET_IMAGE_DIGEST"] = VALID_DIGEST
            env["TARGET_MIGRATION_VERSION"] = "20261230_0001_init"
            passed = subprocess.run(["bash", stub_script], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(passed.returncode, 0, passed.stderr)
            self.assertTrue(os.path.exists(marker))

    def test_n10_feat_and_fix_merged_never_route_to_s5_deploy(self) -> None:
        for branch in ("feat/bid-workbench-v1", "fix/bid-workbench-v1"):
            res = route.route(branch, "merged")
            self.assertEqual(res["next_bot"], route.S4)
            self.assertEqual(res["action"], "verify")
            self.assertFalse(any(t["bot"] == route.S5 for t in res["tasks"]))

    def test_p1_and_p3_valid_staging_passes_while_prod_remains_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, sha = self._init_repo(tmp)
            record = self._write_record(os.path.join(tmp, "uat.json"), sha)
            res = self._run_gate(
                repo,
                record,
                f"owner-local-uat-approved:{sha}",
                {"TARGET_IMAGE_DIGEST": VALID_DIGEST, "TARGET_MIGRATION_VERSION": "20261230_0001_init"},
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn(f"main@{sha}", res.stdout)
            self.assertIn("orca-item:141", res.stdout)

            # P3: 同版本通过预发门禁后，未授 RELEASE_APPROVAL 时生产门禁仍须确定性拦截
            prod_env = dict(os.environ)
            prod_env.pop("RELEASE_APPROVAL", None)
            prod_env["STAGING_APPROVAL"] = f"owner-local-uat-approved:{sha}"
            prod_res = subprocess.run(["bash", PROD_GATE], cwd=repo, env=prod_env, capture_output=True, text=True)
            self.assertEqual(prod_res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
