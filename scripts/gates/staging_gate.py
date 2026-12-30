#!/usr/bin/env python3
"""预发部署前置硬门禁：核验项目负责人本地试用通过记录与同版本放行口令。

本模块只负责确定性门禁校验（分支、工作区、脱敏验收记录、版本绑定与放行口令），
不负责执行任何云端部署、不接触生产凭据、不发起网络请求。
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
import json
import os
import re
import subprocess
import sys
from typing import Optional

GATE_DIR = os.path.dirname(os.path.abspath(__file__))
if GATE_DIR not in sys.path:
    sys.path.insert(0, GATE_DIR)

import rules
import secrets_scan

EXIT_PASS = 0
EXIT_BLOCKED = 2

SCHEMA_VERSION = "1.0"
APPROVED_VERDICT = "approved"
APPROVAL_PREFIX = "owner-local-uat-approved:"
DEFAULT_RECORD_PATH = "deploy/local-uat-approval.json"
DEFAULT_MAX_AGE_DAYS = 14

SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
IMAGE_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
MIGRATION_RE = re.compile(r"^\S{1,128}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

REQUIRED_FIELDS = (
    "schema_version",
    "slug",
    "commit_sha",
    "image_digest",
    "migration_version",
    "accepted_at",
    "owner_verdict",
    "decision_ref",
)


@dataclass(frozen=True)
class GateConfig:
    """预发门禁单次校验所需的边界入参集合。"""

    record_path: str
    approval_token: str
    target_image_digest: str
    target_migration_version: str
    today: date
    max_age_days: int
    cwd: str


def read_git_state(cwd: str) -> tuple[str, str, bool]:
    """读取当前仓库分支、HEAD 提交号与工作区是否脏。失败时抛出 RuntimeError。"""
    def run_git(*args: str) -> str:
        res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"无法读取 Git 状态（git {' '.join(args)}）：{res.stderr.strip()}")
        return res.stdout

    branch = run_git("rev-parse", "--abbrev-ref", "HEAD").strip()
    head_sha = run_git("rev-parse", "HEAD").strip()
    dirty = bool(run_git("status", "--porcelain").strip())
    return branch, head_sha, dirty


def validate_git_state(branch: str, head_sha: str, dirty: bool) -> list[str]:
    """校验 Git 分支与工作区前提，返回拦截原因列表。"""
    errors: list[str] = []
    if branch != "main":
        errors.append(f"预发部署只能从 main 分支发起（当前分支：{branch}）")
    if dirty:
        errors.append("工作区存在未提交改动，拒绝执行预发部署")
    if not SHA40_RE.match(head_sha):
        errors.append("无法取得合法的 40 位 HEAD 提交号")
    return errors


def load_record_file(record_path: str) -> tuple[Optional[dict[str, object]], str, list[str]]:
    """读取并解析本地试用通过记录 JSON；返回 (记录字典, 原始文本, 错误列表)。"""
    if not record_path.strip():
        return None, "", ["未指定本地试用通过记录路径（请设置 LOCAL_UAT_RECORD 或传入 --record）"]
    if not os.path.isfile(record_path):
        return None, "", [f"缺少项目负责人本地试用通过记录文件：{record_path}"]
    try:
        with open(record_path, "r", encoding="utf-8") as handle:
            raw_text = handle.read()
    except OSError as exc:
        return None, "", [f"无法读取本地试用通过记录文件：{exc.strerror or str(exc)}"]
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return None, raw_text, [f"本地试用通过记录 JSON 格式损坏（第 {exc.lineno} 行）"]
    if not isinstance(parsed, dict):
        return None, raw_text, ["本地试用通过记录根节点必须为 JSON 对象"]
    return parsed, raw_text, []


def _validate_accepted_date(raw_date: object, today: date, max_age_days: int) -> list[str]:
    """校验验收日期格式、不得晚于当日及未超出有效期。"""
    if not isinstance(raw_date, str) or not DATE_RE.match(raw_date):
        return ["验收日期 accepted_at 必须为 YYYY-MM-DD 格式"]
    try:
        accepted = date.fromisoformat(raw_date)
    except ValueError:
        return ["验收日期 accepted_at 不是有效的日历日期"]
    if accepted > today:
        return [f"验收日期 accepted_at（{raw_date}）晚于当前日期（{today.isoformat()}）"]
    age_days = (today - accepted).days
    if age_days > max_age_days:
        return [f"本地试用通过记录已过期（已过 {age_days} 天，超过上限 {max_age_days} 天），需重新本地复测确认"]
    return []


def validate_record_fields(
    record: dict[str, object],
    head_sha: str,
    today: date,
    max_age_days: int,
) -> list[str]:
    """校验本地试用通过记录的必填字段、负责人明确结论、提交绑定与有效期。"""
    errors: list[str] = []
    missing = [f for f in REQUIRED_FIELDS if not isinstance(record.get(f), str) or not str(record.get(f)).strip()]
    if missing:
        errors.append(f"本地试用通过记录缺少必填字段或类型非法：{', '.join(missing)}")
        return errors

    if record["schema_version"] != SCHEMA_VERSION:
        errors.append(f"不支持的记录版本 schema_version（仅支持 {SCHEMA_VERSION}）")
    if not rules.SLUG_RE.match(str(record["slug"])):
        errors.append("需求标识 slug 格式不合法（仅允许小写字母、数字和连字符）")
    if record["owner_verdict"] != APPROVED_VERDICT:
        errors.append(
            "项目负责人尚未明确确认本地试用通过（owner_verdict 必须严格为 approved；"
            "团队自测、PR 合并或未回复均不可替代放行）"
        )
    commit_sha = str(record["commit_sha"])
    if not SHA40_RE.match(commit_sha) or commit_sha != head_sha:
        errors.append(f"验收记录提交号与当前 main@HEAD（{head_sha}）不一致，禁止跨版本复用记录")
    if not IMAGE_DIGEST_RE.match(str(record["image_digest"])):
        errors.append("镜像摘要 image_digest 必须符合 sha256:<64位小写十六进制> 格式")
    if not MIGRATION_RE.match(str(record["migration_version"])):
        errors.append("迁移版本 migration_version 必须为不含空白字符的非空版本标识")
    decision_ref = str(record["decision_ref"]).strip()
    if "\n" in decision_ref or len(decision_ref) > 200:
        errors.append("决策依据 decision_ref 必须为 200 字以内的单行追溯标识")
    if "notes" in record and not isinstance(record["notes"], str):
        errors.append("备注 notes 若存在则必须为字符串")
    errors.extend(_validate_accepted_date(record["accepted_at"], today, max_age_days))
    return errors


def validate_target_bindings(
    record: dict[str, object],
    target_image_digest: str,
    target_migration_version: str,
) -> list[str]:
    """核对待部署构建的镜像摘要与迁移版本是否与本地验收记录完全一致。"""
    errors: list[str] = []
    if target_image_digest and record.get("image_digest") != target_image_digest:
        errors.append("待部署镜像摘要与本地试用通过记录中的 image_digest 不一致")
    if target_migration_version and record.get("migration_version") != target_migration_version:
        errors.append("待部署迁移版本与本地试用通过记录中的 migration_version 不一致")
    return errors


def validate_approval_token(approval_token: str, head_sha: str) -> list[str]:
    """核验项目负责人授予的同版本预发运行时放行口令（不在错误中回显传入值）。"""
    expected = f"{APPROVAL_PREFIX}{head_sha}"
    if not approval_token or approval_token != expected:
        return [
            "缺少有效的项目负责人同版本预发放行口令（Agent 不得自行构造或复用旧提交口令）；"
            f"确认后需提供 STAGING_APPROVAL={expected}"
        ]
    return []


def scan_record_secrets(record_path: str, raw_text: str) -> list[str]:
    """复用仓库密钥与敏感信息扫描规则，确保验收记录不含凭据或个人敏感信息。"""
    if not raw_text:
        return []
    label = os.path.basename(record_path) or "local-uat-approval.json"
    if not label.endswith(".json"):
        label = f"{label}.json"
    lines = [(label, line) for line in raw_text.splitlines()]
    return [f"验收记录未通过脱敏扫描：{msg}" for msg in secrets_scan.check_added_lines(lines)]


def parse_max_age_days(raw: Optional[str]) -> tuple[Optional[int], Optional[str]]:
    """解析记录有效期上限天数，返回 (天数, 错误消息)。"""
    if raw is None or not raw.strip():
        return DEFAULT_MAX_AGE_DAYS, None
    try:
        value = int(raw.strip())
    except ValueError:
        return None, "STAGING_APPROVAL_MAX_AGE_DAYS 必须为非负整数"
    if value < 0:
        return None, "STAGING_APPROVAL_MAX_AGE_DAYS 不能为负数"
    return value, None


def evaluate_gate(config: GateConfig) -> tuple[int, list[str], Optional[dict[str, object]]]:
    """执行预发门禁全量校验，返回 (退出码, 拦截错误列表, 通过时的记录字典)。"""
    try:
        branch, head_sha, dirty = read_git_state(config.cwd)
    except RuntimeError as exc:
        return EXIT_BLOCKED, [str(exc)], None

    errors = validate_git_state(branch, head_sha, dirty)
    record, raw_text, load_errors = load_record_file(config.record_path)
    errors.extend(load_errors)
    errors.extend(scan_record_secrets(config.record_path, raw_text))

    if record is not None:
        errors.extend(validate_record_fields(record, head_sha, config.today, config.max_age_days))
        errors.extend(
            validate_target_bindings(record, config.target_image_digest, config.target_migration_version)
        )
    if SHA40_RE.match(head_sha):
        errors.extend(validate_approval_token(config.approval_token, head_sha))

    if errors:
        return EXIT_BLOCKED, errors, None
    return EXIT_PASS, [], record


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """解析命令行参数，未传参数时回退至对应环境变量。"""
    parser = argparse.ArgumentParser(description="智能标书工作台预发部署前置硬门禁")
    parser.add_argument("--record", default=os.environ.get("LOCAL_UAT_RECORD", DEFAULT_RECORD_PATH))
    parser.add_argument("--approval", default=os.environ.get("STAGING_APPROVAL", ""))
    parser.add_argument("--image-digest", default=os.environ.get("TARGET_IMAGE_DIGEST", ""))
    parser.add_argument("--migration-version", default=os.environ.get("TARGET_MIGRATION_VERSION", ""))
    parser.add_argument("--today", default="", help="测试用基准日期（YYYY-MM-DD）")
    parser.add_argument("--max-age-days", default=os.environ.get("STAGING_APPROVAL_MAX_AGE_DAYS"))
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """CLI 入口：拦截返回退出码 2，全部校验通过返回 0。"""
    args = _parse_args(argv)
    max_age_days, age_err = parse_max_age_days(args.max_age_days)
    if age_err is not None or max_age_days is None:
        print(f"❌ 预发门禁配置非法：{age_err}", file=sys.stderr)
        return EXIT_BLOCKED

    today = date.today()
    if args.today:
        try:
            today = date.fromisoformat(args.today)
        except ValueError:
            print("❌ --today 参数必须为 YYYY-MM-DD 格式", file=sys.stderr)
            return EXIT_BLOCKED

    config = GateConfig(
        record_path=args.record,
        approval_token=args.approval,
        target_image_digest=args.image_digest.strip(),
        target_migration_version=args.migration_version.strip(),
        today=today,
        max_age_days=max_age_days,
        cwd=os.getcwd(),
    )
    code, errors, record = evaluate_gate(config)
    if code != EXIT_PASS or record is None:
        for msg in errors:
            print(f"❌ {msg}", file=sys.stderr)
        print("❌ 预发门禁拦截：缺少有效的项目负责人同版本本地试用通过放行，已停止任何预发动作。", file=sys.stderr)
        return EXIT_BLOCKED

    print(
        f"✅ 预发门禁通过：main@{record['commit_sha']}"
        f"（需求：{record['slug']}，依据：{record['decision_ref']}，验收日期：{record['accepted_at']}）"
    )
    return EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
