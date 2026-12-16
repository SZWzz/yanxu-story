"""Default checkout is local-first: no account service, no private market, no login."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def _root_snapshot(tmp_path: Path):
    from backend.bootstrap.config import load_config_snapshot

    return load_config_snapshot(
        source_root=REPO_ROOT,
        cwd=REPO_ROOT,
        environ={
            "STORYIDE_CONFIG_FILE": str(REPO_ROOT / "config.yaml"),
            "NOTES_DIR": str(tmp_path / "vault"),
            "PLUGINS_DIR": str(tmp_path / "plugins"),
            "STORYIDE_PROVIDER_CONFIG_FILE": str(tmp_path / "providers.json"),
            "STORYIDE_PLUGIN_TRUST_FILE": str(tmp_path / "trust.json"),
            "STORYIDE_MCP_CONFIG_FILE": str(tmp_path / "mcp-servers.json"),
            "STORYIDE_MCP_SECRETS_FILE": str(tmp_path / "mcp-secrets.json"),
        },
    )


def test_repository_config_is_local_first_without_private_account_or_market_defaults():
    config = yaml.safe_load((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"))

    assert config["authentication"]["enabled"] is False
    assert config["identity"]["url"] == ""
    assert config["identity"].get("ca_bundle", "") == ""
    assert config["marketplace"]["url"] == ""
    assert config["marketplace"].get("catalog_public_key", "") == ""
    assert config["licensing"]["enforce"] is False


def test_default_app_serves_config_and_redirects_login_to_the_workspace(tmp_path):
    from fastapi.testclient import TestClient

    from backend import main

    snapshot = _root_snapshot(tmp_path)
    app = main.create_app(snapshot)
    with TestClient(app) as client:
        config = client.get("/api/config")
        login = client.get("/login", follow_redirects=False)
        market = client.get("/api/plugins/market")

    assert config.status_code == 200, config.text[:300]
    body = config.json()
    assert body["identity"] == {
        "configured": False,
        "signedIn": False,
        "email": "",
        "displayName": "",
    }
    assert body["authentication"]["enabled"] is False
    assert login.status_code in {302, 303, 307}
    assert login.headers["location"] == "/"
    assert market.status_code == 400
    detail = market.json()["detail"]
    assert detail["code"] == "not_configured"
    assert "手动安装" in detail["message"]
    assert "账号服务" not in detail["message"]
