import subprocess

import pytest

from pc_advisor import runner
from pc_advisor.runner import ALLOWED_COMMANDS, CommandNotAllowed, run_allowed


def test_unknown_key_raises():
    with pytest.raises(CommandNotAllowed):
        run_allowed("rm")


def test_shell_metacharacters_not_interpreted():
    with pytest.raises(CommandNotAllowed):
        run_allowed("x; id")


def test_missing_binary_returns_none(monkeypatch):
    monkeypatch.setitem(ALLOWED_COMMANDS, "ghost", ("definitely-not-a-binary-xyz",))
    assert run_allowed("ghost") is None


def test_timeout_returns_none(monkeypatch):
    monkeypatch.setitem(ALLOWED_COMMANDS, "slow", ("sleep", "5"))
    assert run_allowed("slow", timeout=0.2) is None


def test_nonzero_exit_returns_none(monkeypatch):
    monkeypatch.setitem(ALLOWED_COMMANDS, "bad", ("false",))
    assert run_allowed("bad") is None


def test_success_returns_stdout(monkeypatch):
    monkeypatch.setitem(ALLOWED_COMMANDS, "hi", ("echo", "hello"))
    assert run_allowed("hi") == "hello\n"


def test_no_shell(monkeypatch):
    calls = {}

    def fake_run(argv, **kwargs):
        calls["argv"] = argv
        calls["kwargs"] = kwargs
        return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    assert run_allowed("lscpu") == "ok"
    assert isinstance(calls["argv"], (list, tuple))
    assert tuple(calls["argv"]) == ALLOWED_COMMANDS["lscpu"]
    assert calls["kwargs"]["shell"] is False
    assert calls["kwargs"]["timeout"] == 5.0
    assert calls["kwargs"]["env"] == {
        "LC_ALL": "C",
        "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
    }


def test_output_is_capped(monkeypatch):
    monkeypatch.setattr(runner, "MAX_OUTPUT_CHARS", 5)
    monkeypatch.setitem(ALLOWED_COMMANDS, "hi", ("echo", "hello world"))
    assert run_allowed("hi") == "hello"


def test_metacharacters_in_argv_stay_literal_real_subprocess(monkeypatch):
    monkeypatch.setitem(ALLOWED_COMMANDS, "echo_test", ("echo", "a; echo b"))
    assert run_allowed("echo_test") == "a; echo b\n"


def test_parent_env_not_leaked_real_subprocess(monkeypatch):
    monkeypatch.setenv("SECRET_X", "1")
    monkeypatch.setitem(ALLOWED_COMMANDS, "env_test", ("env",))
    out = run_allowed("env_test")
    assert out is not None
    assert "SECRET_X" not in out
    assert "LC_ALL=C" in out


def test_allowlist_has_only_the_commands_the_collectors_use():
    assert set(ALLOWED_COMMANDS) == {"lscpu", "lspci", "lsblk", "dmidecode_memory"}
