"""Tests for P2-6 production rate-limit switch and Phase 3 architecture refactoring."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.bootstrap.config import ConfigError, load_config_snapshot
from backend.vault_storage_registry import (
    STORAGE_DOMAINS,
    backup_domain_pairs,
    get_storage_domain,
    goal_cleanup_specs,
    vault_storage_health,
)


def _write_minimal_config(tmp_path: Path, extra_server: str = "") -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        f"""
app:
  name: Yanxu Story Test
  version: 0.6.0
server:
  host: 127.0.0.1
  port: 8000
  allowed_origins:
    - http://127.0.0.1:8000
{extra_server}
storage:
  notes_dir: {tmp_path / "vault"}
  plugins_dir: {tmp_path / "plugins"}
authentication:
  enabled: false
story:
  project_id: default
""".lstrip(),
        encoding="utf-8",
    )
    (tmp_path / "VERSION").write_text("0.6.0-test\n", encoding="utf-8")
    return cfg


def test_rate_limit_switch_defaults_and_overrides(tmp_path: Path) -> None:
    cfg = _write_minimal_config(tmp_path)

    # Loopback-only local app stays off by default.
    local = load_config_snapshot(
        source_root=tmp_path,
        cwd=tmp_path,
        environ={},
    )
    assert local.options["rate_limit_enabled"] is False

    # Exposed deployments enable rate limiting automatically without DEMO_MODE.
    with_share = load_config_snapshot(
        source_root=tmp_path,
        cwd=tmp_path,
        environ={"SHARE_PUBLIC_ORIGIN": "https://share.example.com"},
    )
    assert with_share.options["rate_limit_enabled"] is True

    with_auth = load_config_snapshot(
        source_root=tmp_path,
        cwd=tmp_path,
        environ={
            "AUTHENTICATION_ENABLED": "true",
            "AUTHENTICATION_PASSWORD": "secret-password-123",
            "AUTHENTICATION_SECRET_KEY": "test-secret-key-for-rate-limit-check",
        },
    )
    assert with_auth.options["rate_limit_enabled"] is True

    # Explicit env override wins over both defaults and config file.
    forced_on = load_config_snapshot(
        source_root=tmp_path,
        cwd=tmp_path,
        environ={"RATE_LIMIT_ENABLED": "true"},
    )
    assert forced_on.options["rate_limit_enabled"] is True

    _write_minimal_config(tmp_path, extra_server="  rate_limiting_enabled: true\n")
    forced_off = load_config_snapshot(
        source_root=tmp_path,
        cwd=tmp_path,
        environ={"RATE_LIMIT_ENABLED": "false"},
    )
    assert forced_off.options["rate_limit_enabled"] is False

    with pytest.raises(ConfigError, match="RATE_LIMIT_ENABLED"):
        load_config_snapshot(
            source_root=tmp_path,
            cwd=tmp_path,
            environ={"RATE_LIMIT_ENABLED": "maybe"},
        )


def test_vault_storage_registry_covers_all_seven_domains(tmp_path: Path) -> None:
    domain_ids = {spec.domain_id for spec in STORAGE_DOMAINS}
    assert domain_ids == {
        "story",
        "agent",
        "knowledge",
        "simulations",
        "goals",
        "goal_evidence",
        "auth",
    }
    assert get_storage_domain("auth").backup_member is None
    assert ("goals.sqlite3", "goals/goals.sqlite3") in backup_domain_pairs()
    assert dict(goal_cleanup_specs())["goals.sqlite3"]

    state_dir = tmp_path / ".storyide"
    state_dir.mkdir()
    (state_dir / "story.sqlite3").write_bytes(b"sqlite")
    health = vault_storage_health(state_dir)
    assert health["story"]["exists"] is True
    assert health["story"]["size_bytes"] == 6
    assert health["auth"]["included_in_project_backup"] is False


def test_main_app_and_create_app_share_identical_middleware_stack(tmp_path: Path) -> None:
    from backend import main

    cfg = _write_minimal_config(tmp_path)
    snapshot = load_config_snapshot(
        source_root=tmp_path,
        cwd=tmp_path,
        environ={"RATE_LIMIT_ENABLED": "true"},
    )
    isolated = main.create_app(snapshot)
    main_stack = [m.cls.__name__ for m in main.app.user_middleware]
    isolated_stack = [m.cls.__name__ for m in isolated.user_middleware]
    assert main_stack == isolated_stack
    assert main_stack[0] == "RuntimeBindingMiddleware"
    assert main_stack[1] == "CORSMiddleware"
    assert isolated.state.limiter.enabled is True
