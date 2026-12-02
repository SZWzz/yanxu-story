"""密钥与工具设置按账号分命名空间：仍只在本机，但不再是一份机器级全局文件。

作者裁定（见 `docs/superpowers/plans/2026-12-01-account-workspace-and-settings.md`）：
NAS 不存任何 provider / web-search / MCP 密钥，密钥始终只留本机。账号在这里的唯一作用
是**选一个目录**，所以换账号不会串用凭据，也不会因为共享一份全局文件而互相看到额度。

这三条是本期要守住的：

1. 写入永远落在当前账号的命名空间；
2. 读取是"账号优先 + legacy 兜底"，升级后旧密钥继续可用；
3. legacy 文件在作者显式认领前不动（认领只复制，不删除、不改写）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_config_dir(tmp_path, monkeypatch):
    """Keep every secret file under the test's XDG dir."""

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for name in (
        "STORYIDE_PROVIDER_CONFIG_FILE",
        "STORYIDE_MCP_CONFIG_FILE",
        "STORYIDE_MCP_SECRETS_FILE",
        "STORYIDE_IDENTITY_KEY",
        "STORYIDE_PROVIDER_API_KEY",
        "STORYIDE_OPENAI_API_KEY",
        "OPENCODE_AUTH_FILE",
    ):
        monkeypatch.delenv(name, raising=False)


def _as_account(monkeypatch, account: str) -> None:
    from backend import provider_credentials

    monkeypatch.setattr(provider_credentials, "account_secrets_namespace", lambda: account)


def _base_registry(tmp_path) -> Path:
    return tmp_path / "xdg" / "storyide" / "agent" / "providers.json"


def test_the_registry_path_carries_the_account_namespace(tmp_path, monkeypatch):
    from backend.provider_credentials import base_credentials_path, provider_credentials_path

    _as_account(monkeypatch, "")
    assert provider_credentials_path() == base_credentials_path()

    _as_account(monkeypatch, "usr_alice")
    path = provider_credentials_path()
    assert path.parts[-3:] == ("accounts", "usr_alice", "providers.json")


def test_writes_go_to_the_account_and_the_legacy_file_stays_untouched(tmp_path, monkeypatch):
    from backend import provider_credentials as credentials

    _as_account(monkeypatch, "")
    legacy = credentials.provider_credentials_path()
    credentials.set_provider_api_key("openai", "sk-legacy-machine")
    legacy_bytes = legacy.read_bytes()

    _as_account(monkeypatch, "usr_alice")
    credentials.set_provider_api_key("typesafe", "sk-alice-only")

    assert legacy.read_bytes() == legacy_bytes, "账号写入不能改写机器级全局文件"
    account_file = credentials.provider_credentials_path()
    assert account_file.exists()
    assert account_file.parts[-2] == "usr_alice"


def test_reads_merge_legacy_with_the_account_taking_priority(tmp_path, monkeypatch):
    from backend import provider_credentials as credentials

    _as_account(monkeypatch, "")
    credentials.set_provider_api_key("openai", "sk-legacy-machine")
    credentials.set_provider_api_key("typesafe", "sk-legacy-typesafe")

    _as_account(monkeypatch, "usr_alice")
    credentials.set_provider_api_key("openai", "sk-alice-priority")

    merged = credentials.read_provider_credentials()
    assert merged["openai"] == "sk-alice-priority", "账号命名空间优先"
    assert merged["typesafe"] == "sk-legacy-typesafe", "账号里没有的仍从 legacy 读得到"


def test_each_account_sees_only_its_own_keys(tmp_path, monkeypatch):
    from backend import provider_credentials as credentials

    _as_account(monkeypatch, "usr_alice")
    credentials.set_provider_api_key("openai", "sk-alice")

    _as_account(monkeypatch, "usr_bob")
    assert credentials.read_provider_credentials() == {}
    credentials.set_provider_api_key("openai", "sk-bob")

    _as_account(monkeypatch, "usr_alice")
    assert credentials.read_provider_credentials()["openai"] == "sk-alice"

    _as_account(monkeypatch, "usr_bob")
    assert credentials.read_provider_credentials()["openai"] == "sk-bob"


def test_claiming_legacy_credentials_copies_them_into_one_account(tmp_path, monkeypatch):
    from backend import provider_credentials as credentials

    _as_account(monkeypatch, "")
    credentials.set_provider_api_key("openai", "sk-legacy-machine")
    legacy = credentials.provider_credentials_path()
    legacy_bytes = legacy.read_bytes()

    claimed = credentials.claim_legacy_credentials("usr_alice")
    assert claimed["providers"] >= 1

    _as_account(monkeypatch, "usr_alice")
    assert credentials.read_provider_credentials()["openai"] == "sk-legacy-machine"
    assert legacy.read_bytes() == legacy_bytes, "认领只复制，绝不删除或改写共享文件"

    # 认领之后，账号里的值才是权威
    credentials.set_provider_api_key("openai", "sk-alice-rotated")
    assert credentials.read_provider_credentials()["openai"] == "sk-alice-rotated"


def test_every_account_namespace_counts_as_secret_material(tmp_path, monkeypatch):
    from backend import provider_credentials as credentials

    _as_account(monkeypatch, "usr_alice")
    credentials.set_provider_api_key("openai", "sk-alice")

    _as_account(monkeypatch, "")
    paths = credentials.secret_file_paths()
    assert any("accounts" in path.parts and "usr_alice" in path.parts for path in paths)
    assert credentials.base_credentials_path() in paths


# ── MCP 与 web search 跟着同一套命名空间 ───────────────────────────────


def test_mcp_registry_and_secrets_are_namespaced_and_legacy_readable(tmp_path, monkeypatch):
    from backend import mcp_secrets, mcp_settings

    _as_account(monkeypatch, "")
    legacy_settings = mcp_settings.mcp_settings_path()
    legacy_settings.parent.mkdir(parents=True, exist_ok=True)
    legacy_settings.write_text(
        json.dumps({"version": 1, "revision": 3, "servers": {"demo": {"command": "demo"}}}),
        encoding="utf-8",
    )

    _as_account(monkeypatch, "usr_alice")
    namespaced = mcp_settings.mcp_settings_path()
    assert namespaced.parts[-3:] == ("accounts", "usr_alice", "mcp-servers.json")
    # 账号里还没有文件：旧的服务目录仍然可读，但下一次写入会落到账号目录
    assert mcp_settings.mcp_settings_revision() == 3

    secrets_path = mcp_secrets.mcp_secrets_path()
    assert secrets_path.parts[-3:] == ("accounts", "usr_alice", "mcp-secrets.json")
    files = mcp_secrets.mcp_secret_file_paths()
    assert any("accounts" in path.parts and "usr_alice" in path.parts for path in files)


def test_web_search_config_falls_back_to_the_legacy_file(tmp_path, monkeypatch):
    from backend import provider_credentials as credentials
    from backend import web_search_settings

    _as_account(monkeypatch, "")
    credentials.set_provider_api_key("openai", "sk-legacy")
    legacy = web_search_settings._settings_path()
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(
        json.dumps({"version": 1, "provider": "searxng", "searxng_base_url": "http://127.0.0.1:8888"}),
        encoding="utf-8",
    )

    _as_account(monkeypatch, "usr_alice")
    config = web_search_settings.read_web_search_config()
    assert config["provider"] == "searxng"
    assert config["searxng_base_url"] == "http://127.0.0.1:8888"


def test_signing_in_switches_the_local_secret_namespace(tmp_path, monkeypatch):
    """端到端：登录 alice 后，引擎的密钥命名空间就是 alice，登出回到 legacy。"""

    import json as _json

    from fastapi.testclient import TestClient

    from backend import main
    from backend.bootstrap.config import load_config_snapshot
    from backend.remote import identity

    root = tmp_path / "cfg"
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.yaml"
    config_path.write_text(
        "app:\n  name: Namespace\n"
        "server:\n  host: 127.0.0.1\n  port: 8000\n  allowed_origins: [http://127.0.0.1:8000]\n"
        f"storage:\n  notes_dir: {tmp_path / 'vault'}\n  plugins_dir: {tmp_path / 'plugins'}\n"
        "authentication:\n  enabled: false\n  password: ''\n  api_key: ''\n  secret_key: 'ns-secret'\n"
        "identity:\n  url: http://nas.test:18080\n  device_name: Test\n"
        "story:\n  project_id: default\n",
        encoding="utf-8",
    )
    (root / "VERSION").write_text("9.0.0-test\n", encoding="utf-8")
    snapshot = load_config_snapshot(
        source_root=root,
        cwd=root,
        environ={
            "STORYIDE_CONFIG_FILE": str(config_path),
            "STORYIDE_IDENTITY_STORE": str(tmp_path / "identity" / "tokens.json"),
        },
    )

    class _Resp:
        def __init__(self, payload, status=200):
            self.status = status
            self._body = _json.dumps(payload).encode()
            self.headers = {}

        def read(self, _n=-1):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def opener(request, timeout=0):
        if request.full_url.endswith("/v1/auth/login"):
            return _Resp(
                {
                    "access_token": "yxat_alice",
                    "refresh_token": "yxrt_alice",
                    "expires_in": 900,
                    "user": {"user_id": "usr_alice", "email": "alice@example.com", "status": "active"},
                }
            )
        return _Resp({"user_id": "usr_alice", "email": "alice@example.com", "status": "active"})

    monkeypatch.setattr(identity.urlrequest, "urlopen", opener)

    with TestClient(main.create_app(snapshot)) as client:
        client.post("/login", data={"email": "alice@example.com", "password": "x"}, follow_redirects=False)
        runtime = client.app.state.runtime
        signed_in = getattr(runtime, "identity_account_id", "")
        client.post("/api/auth/identity/logout", headers={"Origin": "http://127.0.0.1:8000"})
        signed_out = getattr(runtime, "identity_account_id", "")

    assert signed_in == "usr_alice"
    assert signed_out == ""


def test_the_cli_claims_legacy_secrets_for_one_account(tmp_path, capsys):
    from backend.cli import cli_main
    import backend.provider_credentials as creds

    # legacy 写在全局命名空间里
    original = creds.account_secrets_namespace
    creds.account_secrets_namespace = lambda: ""
    try:
        creds.set_provider_api_key("openai", "sk-legacy-machine")
    finally:
        creds.account_secrets_namespace = original

    assert cli_main(["vault-owner", "--claim-secrets", "--user", "usr_alice"]) == 0
    assert '"status": "claimed"' in capsys.readouterr().out

    creds.account_secrets_namespace = lambda: "usr_alice"
    try:
        assert creds.read_provider_credentials()["openai"] == "sk-legacy-machine"
    finally:
        creds.account_secrets_namespace = original
