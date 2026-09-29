from __future__ import annotations

from pathlib import Path

import pytest


def _inputs(root: Path, *, port: str = "8123") -> tuple[Path, dict[str, str]]:
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        "app:\n"
        "  name: File Name\n"
        "  version: placeholder\n"
        "server:\n"
        "  host: 127.0.0.1\n"
        f"  port: {port}\n"
        "  allowed_origins: [http://127.0.0.1:8000]\n"
        "storage:\n"
        f"  notes_dir: {root / 'file-vault'}\n"
        f"  plugins_dir: {root / 'file-plugins'}\n"
        "authentication:\n"
        "  enabled: false\n"
        "  password: ''\n"
        "  password_hash: ''\n"
        "  api_key: ''\n"
        "  secret_key: ''\n"
        "story:\n"
        "  project_id: file-project\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("7.2.1-test\n", encoding="utf-8")
    env = {
        "STORYIDE_CONFIG_FILE": str(config_path),
        "APP_NAME": "Environment Name",
        "STORYIDE_HOST": "localhost",
        "NOTES_DIR": str(root / "env-vault"),
        "PLUGINS_DIR": str(root / "env-plugins"),
        "STORY_PROJECT_ID": "env-project",
        "DEMO_MODE": "true",
    }
    return config_path, env


def test_config_snapshot_uses_explicit_file_then_environment_overrides(tmp_path):
    from backend.bootstrap.config import load_config_snapshot

    config_path, env = _inputs(tmp_path / "first")
    snapshot = load_config_snapshot(source_root=tmp_path / "first", cwd=tmp_path, environ=env)
    values = snapshot.as_dict()

    assert snapshot.config_path == config_path
    assert values["app"]["name"] == "Environment Name"
    assert values["app"]["version"] == "7.2.1-test"
    assert values["server"]["host"] == "localhost"
    assert values["server"]["port"] == 8123
    assert values["storage"]["notes_dir"] == env["NOTES_DIR"]
    assert values["storage"]["plugins_dir"] == env["PLUGINS_DIR"]
    assert snapshot.project_id == "env-project"
    assert snapshot.demo_mode is True
    assert snapshot.options["autosave_delay_ms"] == 1000
    assert snapshot.options["share_public_origin"] == ""


def test_config_snapshot_rejects_invalid_server_port_by_field(tmp_path):
    from backend.bootstrap.config import ConfigError, load_config_snapshot

    _, env = _inputs(tmp_path, port="soon")

    with pytest.raises(ConfigError, match="server.port"):
        load_config_snapshot(source_root=tmp_path, cwd=tmp_path, environ=env)


def test_config_snapshot_rejects_invalid_numeric_runtime_environment(tmp_path):
    from backend.bootstrap.config import ConfigError, load_config_snapshot

    _, env = _inputs(tmp_path)
    env["UPLOAD_MAX_NOTE_MB"] = "six"

    with pytest.raises(ConfigError, match="UPLOAD_MAX_NOTE_MB"):
        load_config_snapshot(source_root=tmp_path, cwd=tmp_path, environ=env)


def test_config_snapshot_resolves_port_environment_override(tmp_path):
    from backend.bootstrap.config import load_config_snapshot

    _, env = _inputs(tmp_path)
    env["PORT"] = "9234"
    snapshot = load_config_snapshot(source_root=tmp_path, cwd=tmp_path, environ=env)

    assert snapshot.as_dict()["server"]["port"] == 9234


def test_config_snapshots_are_independent_mutable_views(tmp_path):
    from backend.bootstrap.config import load_config_snapshot

    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_file, first_env = _inputs(first_root)
    second_file, second_env = _inputs(second_root)
    first = load_config_snapshot(
        source_root=first_root,
        cwd=tmp_path,
        environ=first_env,
    )
    second = load_config_snapshot(
        source_root=second_root,
        cwd=tmp_path,
        environ=second_env,
    )

    first_values = first.as_dict()
    first_values["storage"]["notes_dir"] = str(tmp_path / "mutated")

    assert first.config_path == first_file
    assert second.config_path == second_file
    assert first.as_dict()["storage"]["notes_dir"] == first_env["NOTES_DIR"]
    assert second.as_dict()["storage"]["notes_dir"] == second_env["NOTES_DIR"]
