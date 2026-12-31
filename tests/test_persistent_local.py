# 用隔离目录与显式合成配置检查持久入口的权限、离线装配和操作边界。
# 不读取仓库 .env、不连接 Docker 或模型，实栈演练由本地联调单独执行。
import getpass
import socket
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.dev import persistent_accounts as accounts
from scripts.dev import persistent_local as launcher
from scripts.dev import persistent_stack as stacks
from scripts.dev import persistent_state as state
from scripts.dev.local_stack import Stack
from scripts.dev.persistent_application import model

KEY, BASE, MODEL = state.MODEL_KEYS


def test_environment_is_explicit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "config"
    mark = tmp_path / "executed"
    state.publish(
        path,
        f"{KEY}=fixture\n{MODEL}='deepseek-v4-pro'\n{BASE}=\nOTHER=$(touch {mark})\ntouch {mark}",
    )
    monkeypatch.setenv(KEY, "fake-for-test")
    values = state.settings(path, {KEY: "", "OTHER": "unrelated"})
    assert values == {KEY: "", MODEL: "deepseek-v4-pro", BASE: ""}
    assert model(values) == (None, "deepseek-v4-pro")
    assert model({}) == (None, "deepseek-flash")
    assert not mark.exists()


def test_literal_and_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "config"
    assert state.settings(path, {}) == {}
    state.publish(path, f"{KEY}=$(false)\n{BASE}\n{MODEL}\n")
    assert state.settings(path, {}) == {KEY: "$(false)", BASE: "", MODEL: ""}
    with patch.object(state, "read_private", side_effect=AssertionError):
        assert state.settings(path, dict.fromkeys(state.MODEL_KEYS, ""))[KEY] == ""


@pytest.mark.parametrize("value", ["deepseek-chat", " deepseek-flash", "deepseek-v4-pro "])
def test_invalid_model_even_when_offline(tmp_path: Path, value: str) -> None:
    path = tmp_path / "config"
    state.publish(path, f"{MODEL}={value}")
    with pytest.raises(state.LocalError) as failure:
        model(state.settings(path, {}))
    assert value not in str(failure.value)


def test_secret_is_not_echoed_or_inherited(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {KEY: "fixture-only", MODEL: "deepseek-flash", BASE: "http://127.0.0.1:9"}
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(state.LocalError) as failure:
        model(values)
    assert not set(launcher._environment()).intersection(state.MODEL_KEYS)
    assert all(value not in str(failure.value) for value in values.values())
    assert model({KEY: values[KEY]})[0] is not None


@pytest.mark.parametrize("bad", ["duplicate", "long", "mode", "symlink", "hardlink"])
def test_config_fail_closed(tmp_path: Path, bad: str) -> None:
    path = tmp_path / "config"
    state.publish(path, f"{KEY}=fixture-only")
    other = tmp_path / "other"
    if bad == "mode":
        path.chmod(0o644)
    if bad == "symlink":
        path.rename(other)
        path.symlink_to(other)
    if bad == "hardlink":
        other.hardlink_to(path)
    if bad == "duplicate":
        path.write_text(f"{KEY}=first\n{KEY}=second")
    if bad == "long":
        path.write_bytes(b"." * (state.MAX_BYTES + 1))
    with pytest.raises(state.LocalError, match="配置"):
        state.settings(path, {})


@pytest.mark.parametrize("bad", ["0", "65536", "-1", "8000 ", "http://localhost", "443"])
def test_fixed_loopback_port(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("BID_LOCAL_PORT", bad)
    with pytest.raises(state.LocalError):
        state.local_port()


def test_no_default_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wide = tmp_path / "wide"
    wide.mkdir()
    wide.chmod(0o755)
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    for folder in ("", "relative", str(link), str(wide), str(state.ROOT)):
        monkeypatch.setenv("BID_LOCAL_DIR", folder)
        with pytest.raises(state.LocalError):
            state.directory(create=True)


def test_exclusive_lifetime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BID_LOCAL_DIR", str(tmp_path / "isolated"))
    folder = state.directory(create=True)
    assert folder.stat().st_mode & 0o077 == 0
    with state.exclusive(folder):
        with pytest.raises(state.InUse), state.exclusive(folder):
            pytest.fail("同一实例不能重复启动")
        assert not launcher._stopped(folder)
    assert launcher._stopped(folder)


def test_port_conflict_never_takes_over(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BID_LOCAL_DIR", str(tmp_path / "isolated"))
    with socket.socket() as owner, socket.socket() as channel:
        owner.bind(("127.0.0.1", 0))
        owner.listen()
        monkeypatch.setenv("BID_LOCAL_PORT", str(owner.getsockname()[1]))
        with pytest.raises(state.LocalError, match="端口"):
            launcher._daemon(channel)
        # macOS 不提供可移植的 SO_ACCEPTCONN 查询，直接从原监听者核对通信。
        owner.settimeout(2)
        channel.settimeout(2)
        channel.connect(owner.getsockname())
        connection, _ = owner.accept()
        with connection:
            connection.sendall(b"owner")
            assert channel.recv(5) == b"owner"
    assert not list((tmp_path / "isolated").iterdir())


def test_never_adopt_foreign_files(tmp_path: Path) -> None:
    marker = tmp_path / "preserve"
    marker.write_bytes(b"unrelated")
    with pytest.raises(state.LocalError):
        stacks.PersistentStack(tmp_path, create=True)
    assert marker.read_bytes() == b"unrelated" and not (tmp_path / stacks.STATE).exists()


def test_durable_credentials_and_separate_demo(tmp_path: Path) -> None:
    stack = stacks.PersistentStack(tmp_path, create=True)
    saved = tmp_path / stacks.STATE
    assert saved.stat().st_mode & 0o777 == 0o600
    second = stacks.PersistentStack(tmp_path)
    assert second.name == stack.name
    assert second._root_password() == stack._root_password()
    assert stack._root_password() not in repr(stack)
    assert "/var/lib/postgresql" in " ".join(stack._options("database"))
    assert "/tmp/objects" in " ".join(stack._options("storage"))
    assert "--mount" not in stack._options("auth")
    assert all(not Stack()._options(alias) for alias in stacks.VOLUMES)
    saved.chmod(0o644)
    with pytest.raises(state.LocalError):
        stacks.PersistentStack(tmp_path)


def test_missing_volume_refuses_empty_replacement(tmp_path: Path) -> None:
    stack = stacks.PersistentStack(tmp_path, create=True)
    names = "\n".join(stack.name + "-" + key for key in stacks.VOLUMES)
    with patch.object(stacks, "_docker", return_value=names):
        stack._ensure_volumes()
    with patch.object(stacks, "_docker", return_value="") as docker:
        with pytest.raises(state.LocalError):
            stacks.PersistentStack(tmp_path)._ensure_volumes()
        assert docker.call_count == 1 and docker.call_args.args[:2] == ("volume", "ls")


def test_cannot_stop_by_pid_or_wrong_name(tmp_path: Path) -> None:
    stack = stacks.PersistentStack(tmp_path, create=True)
    listing = f"other unrelated\nown {stack.name}-database"
    responses = ["unix:///local", listing, "", "", "net", ""]
    with patch.object(stacks, "_docker", side_effect=responses) as call:
        stack.close()
    commands = [item.args for item in call.call_args_list]
    assert commands[1][4].startswith("label=" + stacks.LABEL + "=")
    assert commands[2:] == [
        ("stop", "--time", "20", "own"),
        ("rm", "own"),
        ("network", "ls", "--no-trunc", "-q", "--filter", commands[1][4]),
        ("network", "rm", "net"),
    ]


@pytest.mark.parametrize("value", ["short", " " * 15, "中" * 25])
def test_password_limits(value: str) -> None:
    with patch.object(getpass, "getpass", return_value=value):
        with pytest.raises(state.LocalError):
            accounts._password()


def test_no_password_echo_fallback() -> None:
    with patch.object(sys.stdin, "isatty", return_value=False):
        with pytest.raises(state.LocalError):
            accounts._prompt("init")
    request = accounts.Request("init", "operator@example.com", "synthetic-only")
    assert request.password not in repr(request)
    assert request.target not in repr(request)
