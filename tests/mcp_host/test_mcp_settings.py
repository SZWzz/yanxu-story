"""YMC01：用户级 MCP 服务配置与 MCP 秘密命名空间。

锁的是计划 §3.1 的存储合同：

* 非秘密配置住在用户级 JSON 文件里（与 provider 注册表相邻、可用环境变量覆盖），
  不进项目故事表；
* 每次成功写入推进一个 store 级 ``revision``，写入端用 ``expected_revision`` 做 CAS；
* **先完整校验再原子写**：坏配置/写失败都不生效，文件字节与 revision 不变；
* 秘密走独立的加密命名空间，只写不回读；掩码字符串不能覆盖真密钥；
* 删除服务连它的秘密命名空间一起失效。
"""

from __future__ import annotations

import json

import pytest

from backend import mcp_secrets, mcp_settings

STDIO_SERVER = {
    "server_id": "files",
    "display_name": "Files",
    "transport": "stdio",
    "protocol": "2025-11-25",
    "enabled": True,
    "command": "python3",
    "args": ["-m", "demo_server", "--root", "/tmp"],
    "cwd": None,
    "env": {"DEMO_MODE": "readonly"},
    "secret_env": ["DEMO_TOKEN"],
    "inherit_default_environment": True,
    "limits": {"call_timeout": 20.0, "max_tools": 64},
}


def _settings_path() -> "object":
    return mcp_settings.mcp_settings_path()


def test_an_absent_store_is_empty_at_revision_zero_and_creates_nothing(tmp_path, monkeypatch) -> None:
    path = tmp_path / "agent" / "mcp-servers.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(path))

    assert mcp_settings.list_servers() == ()
    assert mcp_settings.mcp_settings_revision() == 0
    assert not path.exists(), "只读视图不得因为被读了一次就落盘"


def test_a_server_round_trips_its_non_secret_fields(tmp_path, monkeypatch) -> None:
    path = tmp_path / "agent" / "mcp-servers.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(path))

    record = mcp_settings.create_server(dict(STDIO_SERVER))

    assert record.revision == 1
    assert mcp_settings.mcp_settings_revision() == 1
    summary = record.public_summary()
    assert summary["server_id"] == "files"
    assert summary["transport"] == "stdio"
    assert summary["protocol"] == "2025-11-25"
    assert summary["command"] == "python3"
    assert summary["args"] == ["-m", "demo_server", "--root", "/tmp"]
    assert summary["env"] == {"DEMO_MODE": "readonly"}
    assert summary["secret_env"] == ["DEMO_TOKEN"]
    assert summary["limits"] == {"call_timeout": 20.0, "max_tools": 64}
    assert mcp_settings.get_server("files").args == ("-m", "demo_server", "--root", "/tmp")

    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["version"] == 1
    assert stored["revision"] == 1
    assert set(stored["servers"]) == {"files"}


def test_a_stale_expected_revision_is_refused_and_changes_nothing(tmp_path, monkeypatch) -> None:
    path = tmp_path / "agent" / "mcp-servers.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(path))
    mcp_settings.create_server(dict(STDIO_SERVER))
    before = path.read_bytes()

    with pytest.raises(mcp_settings.McpSettingsError):
        mcp_settings.update_server(
            "files", {"enabled": False}, expected_revision=0
        )

    assert path.read_bytes() == before
    assert mcp_settings.mcp_settings_revision() == 1
    assert mcp_settings.get_server("files").enabled is True


def test_a_valid_update_bumps_both_revisions(tmp_path, monkeypatch) -> None:
    path = tmp_path / "agent" / "mcp-servers.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(path))
    mcp_settings.create_server(dict(STDIO_SERVER))

    record = mcp_settings.update_server(
        "files", {"display_name": "Files v2"}, expected_revision=1
    )

    assert record.revision == 2
    assert mcp_settings.mcp_settings_revision() == 2
    assert record.display_name == "Files v2"
    assert record.created_at  # 创建时间不因为一次更新而丢失


@pytest.mark.parametrize(
    "overrides",
    [
        {"protocol": "2024-11-05"},
        {"server_id": "Bad Id"},
        {"transport": "carrier-pigeon"},
        {"command": ""},
        {"transport": "streamable_http", "url": "http://example.com/mcp"},
        {"transport": "streamable_http", "url": "https://user:pw@example.com/mcp"},
        {"transport": "streamable_http", "url": "https://example.com/mcp?token=abc"},
        {"limits": {"call_timeout": 0}},
        {"limits": {"max_tools": -1}},
        {"secret_headers": ["Bad\r\nHeader"]},
    ],
)
def test_an_invalid_configuration_never_lands(tmp_path, monkeypatch, overrides) -> None:
    """校验发生在落盘之前：坏配置既不改 revision，也不改文件字节。"""

    path = tmp_path / "agent" / "mcp-servers.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(path))
    mcp_settings.create_server(dict(STDIO_SERVER))
    before = path.read_bytes()

    payload = {**STDIO_SERVER, **overrides}
    with pytest.raises(mcp_settings.McpSettingsError):
        mcp_settings.update_server("files", payload, expected_revision=1)

    assert path.read_bytes() == before
    assert mcp_settings.mcp_settings_revision() == 1


def test_a_failed_write_leaves_the_previous_revision_in_force(tmp_path, monkeypatch) -> None:
    path = tmp_path / "agent" / "mcp-servers.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(path))
    mcp_settings.create_server(dict(STDIO_SERVER))
    before = path.read_bytes()

    def boom(_path, _content, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(mcp_settings, "_atomic_write", boom)
    with pytest.raises(mcp_settings.McpSettingsError):
        mcp_settings.update_server("files", {"enabled": False}, expected_revision=1)

    # 不调 monkeypatch.undo()：它会把本用例自己设的 STORYIDE_MCP_CONFIG_FILE 一起撤掉。
    assert path.read_bytes() == before
    assert json.loads(before)["revision"] == 1
    assert mcp_settings.mcp_settings_revision() == 1
    assert mcp_settings.get_server("files").enabled is True


def test_a_secret_is_write_only_and_never_appears_in_the_config_file(tmp_path, monkeypatch) -> None:
    settings_path = tmp_path / "agent" / "mcp-servers.json"
    secrets_path = tmp_path / "agent" / "mcp-secrets.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(settings_path))
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(secrets_path))
    sentinel = "sentinel-mcp-token-9f3a"

    mcp_settings.create_server(
        {**STDIO_SERVER, "secrets": {"DEMO_TOKEN": sentinel}}
    )

    assert sentinel not in settings_path.read_text(encoding="utf-8")
    assert sentinel not in secrets_path.read_text(encoding="utf-8"), "秘密文件里只能是密文"
    summary = mcp_settings.get_server("files").public_summary()
    assert summary["secret_env"] == ["DEMO_TOKEN"]
    assert sentinel not in json.dumps(summary)
    assert mcp_secrets.mcp_secret_names("files") == ("DEMO_TOKEN",)
    assert mcp_secrets.read_mcp_secrets("files") == {"DEMO_TOKEN": sentinel}


def test_a_masked_placeholder_cannot_overwrite_a_real_secret(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(tmp_path / "agent" / "mcp-servers.json"))
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(tmp_path / "agent" / "mcp-secrets.json"))
    mcp_settings.create_server({**STDIO_SERVER, "secrets": {"DEMO_TOKEN": "real-secret-value"}})

    for masked in ("[REDACTED]", "********", "••••••••"):
        with pytest.raises(mcp_settings.McpSettingsError):
            mcp_settings.update_server(
                "files", {"secrets": {"DEMO_TOKEN": masked}}, expected_revision=1
            )

    assert mcp_secrets.read_mcp_secrets("files") == {"DEMO_TOKEN": "real-secret-value"}


def test_rotating_a_secret_advances_its_own_revision(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(tmp_path / "agent" / "mcp-servers.json"))
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(tmp_path / "agent" / "mcp-secrets.json"))
    mcp_settings.create_server({**STDIO_SERVER, "secrets": {"DEMO_TOKEN": "first-secret-value"}})
    first = mcp_secrets.mcp_secret_revision("files")

    mcp_secrets.set_mcp_secret("files", "DEMO_TOKEN", "second-secret-value")

    assert mcp_secrets.mcp_secret_revision("files") > first
    assert mcp_secrets.read_mcp_secrets("files") == {"DEMO_TOKEN": "second-secret-value"}


def test_a_http_server_keeps_header_values_out_of_the_settings_file(tmp_path, monkeypatch) -> None:
    settings_path = tmp_path / "agent" / "mcp-servers.json"
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(settings_path))
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(tmp_path / "agent" / "mcp-secrets.json"))
    sentinel = "bearer-sentinel-4c21"

    record = mcp_settings.create_server(
        {
            "server_id": "remote",
            "display_name": "Remote",
            "transport": "streamable_http",
            "protocol": "2026-07-28",
            "url": "https://mcp.example.com/mcp",
            "secret_headers": ["Authorization"],
            "secrets": {"Authorization": f"Bearer {sentinel}"},
        }
    )

    summary = record.public_summary()
    assert summary["url"] == "https://mcp.example.com/mcp"
    assert summary["secret_headers"] == ["Authorization"]
    text = settings_path.read_text(encoding="utf-8")
    assert sentinel not in text and "Bearer" not in text
    assert mcp_secrets.read_mcp_secrets("remote") == {"Authorization": f"Bearer {sentinel}"}


def test_deleting_a_server_invalidates_its_secrets(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(tmp_path / "agent" / "mcp-servers.json"))
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(tmp_path / "agent" / "mcp-secrets.json"))
    mcp_settings.create_server({**STDIO_SERVER, "secrets": {"DEMO_TOKEN": "a-real-secret-value"}})

    mcp_settings.delete_server("files", expected_revision=1)

    assert mcp_settings.get_server("files") is None
    assert mcp_secrets.read_mcp_secrets("files") == {}
    assert mcp_secrets.mcp_secret_names("files") == ()
    with pytest.raises(mcp_settings.McpSettingsError):
        mcp_settings.delete_server("files", expected_revision=2)


def test_the_mcp_secret_files_are_registered_as_secret_material(tmp_path, monkeypatch) -> None:
    """备份排除注册要认识这一对新文件：配置被误设进 vault 时仍能被挡住。"""

    from backend.provider_credentials import secret_file_paths

    registry = tmp_path / "agent" / "mcp-secrets.json"
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(registry))

    paths = {path.resolve() for path in secret_file_paths()}
    assert registry.resolve() in paths
    assert registry.with_name("mcp-secrets.key").resolve() in paths


def test_an_empty_working_directory_means_inherit(tmp_path, monkeypatch) -> None:
    """空 cwd 不能原样交给 subprocess：它会被当成一个不存在的目录。"""

    monkeypatch.setenv("STORYIDE_MCP_CONFIG_FILE", str(tmp_path / "agent" / "mcp-servers.json"))
    record = mcp_settings.create_server({**STDIO_SERVER, "cwd": ""})
    assert record.cwd is None
    assert record.public_summary()["cwd"] is None
