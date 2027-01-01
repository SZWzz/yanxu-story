"""Focused safety contracts for the author-approved run_bash adapter."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from backend.agent_tools import (
    AgentToolContext,
    _reject_high_risk_command,
    _safe_process_environment,
    build_story_tool_registry,
)
from backend.story_state import StoryStateError
from backend.story_state import StoryStateStore


def test_bash_policy_rejects_nested_execution_and_embedded_path_options(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    for command in (
        "find . -exec sh -c 'cat /etc/passwd' {} +",
        "awk 'BEGIN { system(\"cat /etc/passwd\") }'",
        "make -f ../outside/Makefile",
        "rg --pre=./preprocessor secret .",
        "git --git-dir=/tmp/other.git status",
        "/bin/echo escaped",
    ):
        with pytest.raises(StoryStateError, match="blocked|policy|workspace|allowlist|executable"):
            _reject_high_risk_command(command, root=root)


def test_bash_policy_only_accepts_direct_allowlisted_argv(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    argv = _reject_high_risk_command("printf 'agent-safe'", root=root)

    assert argv == ["printf", "agent-safe"]


def test_bash_policy_rejects_hidden_and_sensitive_workspace_paths(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()

    for command in (
        "cat .env",
        "cat .env.local",
        "cat .git/config",
        "cat .storyide/state.db",
        "cat config/.secrets/key",
    ):
        with pytest.raises(StoryStateError, match="hidden|sensitive|policy|workspace"):
            _reject_high_risk_command(command, root=root)


def test_bash_environment_does_not_inherit_untrusted_path(monkeypatch, tmp_path):
    evil = tmp_path / "evil-bin"
    evil.mkdir()
    monkeypatch.setenv("PATH", str(evil))

    environment = _safe_process_environment(tmp_path)

    assert str(evil) not in environment["PATH"].split(os.pathsep)
    assert environment["HOME"] == str(tmp_path)
    assert environment["GIT_TERMINAL_PROMPT"] == "0"


@pytest.mark.skipif(os.name != "nt", reason="Windows system installation paths")
def test_windows_command_paths_use_the_machine_installation(monkeypatch, tmp_path):
    from backend.agent_tool_commands import _resolve_safe_executable
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\GitForWindows") as key:
            installed = Path(winreg.QueryValueEx(key, "InstallPath")[0])
    except OSError:
        pytest.skip("No machine installation of Git for Windows")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("PATHEXT", ".CMD")
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path))
    environment = _safe_process_environment(tmp_path)
    assert str(tmp_path) not in environment["PATH"].split(os.pathsep)
    assert Path(environment["SystemRoot"]).is_absolute()
    for name in ("git", "cat", "printf"):
        executable = Path(_resolve_safe_executable(name, tmp_path))
        assert executable.is_relative_to(installed)
        assert executable.name == name + ".exe"


def test_run_bash_executes_the_parsed_argv_without_bash(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
        context_snapshot={"scope": "author"},
    )
    definition = build_story_tool_registry().get("run_bash")
    args = definition.args_model.model_validate({"command": "printf '%s' 'agent literal'"})

    result = asyncio.run(definition.handler(context, args))

    assert result["exit_code"] == 0
    assert result["stdout"] == "agent literal"
    assert result["argv"] == ["printf", "%s", "agent literal"]
    assert result["execution"] == "direct argv; no shell"


def test_run_bash_drains_pipes_without_retaining_unbounded_output(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "large.txt").write_text("x" * 10_000, encoding="utf-8")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=root,
        workspace_root=root,
        context_snapshot={"scope": "author"},
    )
    definition = build_story_tool_registry().get("run_bash")
    args = definition.args_model.model_validate(
        {"command": "cat large.txt", "max_output_chars": 100}
    )

    result = asyncio.run(definition.handler(context, args))

    assert len(result["stdout"]) <= 100
    assert result["stdout_truncated"] is True
