from __future__ import annotations

import base64
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend import plugin_market
from backend.plugin_packages import canonical_json, fingerprint_of


def _envelope() -> tuple[dict, str]:
    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(
        key.public_key().public_bytes_raw()
    ).decode("ascii")
    payload = {
        "title": {"zh": "官方插件"},
        "generated_at": "2026-12-14T00:00:00Z",
        "plugins": [{
            "id": "note_stats",
            "name": "Note Statistics",
            "versions": [
                {"version": "1.0.0", "revoked": False},
                {"version": "2.0.0", "revoked": True},
            ],
        }],
    }
    envelope = {
        "format": 1,
        "revision": "r1",
        "payload": payload,
        "signature": {
            "algorithm": "ed25519",
            "public_key": public,
            "signature": base64.b64encode(key.sign(canonical_json(payload))).decode("ascii"),
            "key_id": fingerprint_of(public),
        },
    }
    return envelope, public


def test_a_signed_catalog_is_accepted_and_tampering_is_rejected():
    envelope, public = _envelope()

    assert plugin_market.verify_catalog(envelope, public)["plugins"][0]["id"] == "note_stats"

    envelope["payload"]["plugins"][0]["name"] = "Tampered"
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.verify_catalog(envelope, public)
    assert caught.value.code == "invalid_catalog"


def test_version_selection_skips_revoked_versions():
    plugin = {
        "versions": [
            {"version": "2.0.0", "revoked": True},
            {"version": "1.0.0", "revoked": False},
        ]
    }

    assert plugin_market._select_version(plugin, None)["version"] == "1.0.0"
    assert plugin_market._select_version(plugin, "1.0.0")["version"] == "1.0.0"
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market._select_version(plugin, "2.0.0")
    assert caught.value.code == "version_not_found"


def test_fetch_catalog_requires_a_pinned_key(monkeypatch):
    class Runtime:
        config = {}

    monkeypatch.delenv("STORYIDE_MARKET_CATALOG_KEY", raising=False)
    monkeypatch.setattr(plugin_market, "_request", lambda runtime, path: b"{}")
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.fetch_catalog(Runtime())
    assert caught.value.code == "catalog_key_missing"


def test_catalog_falls_back_to_the_verified_cache_when_offline(tmp_path, monkeypatch):
    envelope, public = _envelope()
    monkeypatch.setenv("STORYIDE_MARKET_CATALOG_KEY", public)
    monkeypatch.setenv("STORYIDE_PLUGIN_TRUST_FILE", str(tmp_path / "trust.json"))

    class Runtime:
        config = {
            "storage": {"plugins_dir": str(tmp_path / "plugins")},
            "marketplace": {"cache_path": str(tmp_path / "cache.json")},
        }

    responses = [json.dumps(envelope).encode("utf-8")]

    def request(runtime, path):
        if responses:
            return responses.pop()
        raise plugin_market.MarketplaceError("market_unavailable", "offline", 502)

    monkeypatch.setattr(plugin_market, "_request", request)
    first = plugin_market.fetch_catalog(Runtime())
    assert first["cached"] is False
    assert plugin_market.fetch_catalog(Runtime())["cached"] is True


def test_install_refuses_an_untrusted_publisher_then_installs_after_confirmation(
    tmp_path, monkeypatch
):
    import hashlib

    from backend.plugin_packages import verify_package
    from backend.plugins import PluginManager
    from backend.plugin_trust import PluginTrustStore
    from tests.test_plugin_install_api import FakeProcess, _signed_zip

    package = _signed_zip()
    verified = verify_package(package)
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode("ascii")
    payload = {
        "generated_at": "2026-12-14T00:00:00Z",
        "plugins": [{
            "id": verified.manifest.id,
            "name": verified.manifest.name,
            "versions": [{
                "version": verified.manifest.version,
                "sha256": hashlib.sha256(package).hexdigest(),
                "download_path": "/download",
                "revoked": False,
            }],
        }],
    }
    envelope = {
        "format": 1,
        "revision": "r1",
        "payload": payload,
        "signature": {
            "algorithm": "ed25519",
            "public_key": public,
            "signature": base64.b64encode(key.sign(canonical_json(payload))).decode("ascii"),
        },
    }

    class Runtime:
        config = {
            "storage": {"plugins_dir": str(tmp_path / "plugins")},
            "marketplace": {
                "catalog_public_key": public,
                "cache_path": str(tmp_path / "cache.json"),
            },
        }

    def request(runtime, path):
        return (json.dumps(envelope).encode("utf-8") if path == "/catalog" else package)

    monkeypatch.setattr(plugin_market, "_request", request)
    monkeypatch.setattr(plugin_market, "access_token", lambda runtime: "token")
    monkeypatch.setattr(plugin_market, "ensure_plugin_environment", lambda *args: ())
    manager = PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=FakeProcess,
    )
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(plugin_market, "PluginTrustStore", lambda: PluginTrustStore(tmp_path / "trust.json"))

    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.install(Runtime(), verified.manifest.id, verified.manifest.version, trust=False)
    assert caught.value.code == "untrusted_publisher"

    result = plugin_market.install(
        Runtime(), verified.manifest.id, verified.manifest.version, trust=True
    )
    assert result["version"] == verified.manifest.version
    assert manager.get(verified.manifest.id) is not None
    assert manager.get(verified.manifest.id).enabled is True


def test_a_failed_update_restores_the_previous_install(tmp_path, monkeypatch):
    import hashlib

    from backend.plugin_packages import verify_package
    from backend.plugins import PluginManager
    from backend.plugin_trust import PluginTrustStore
    from tests.test_plugin_install_api import FakeProcess, _signed_zip

    package = _signed_zip()
    verified = verify_package(package)
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode("ascii")
    payload = {
        "generated_at": "2026-12-14T00:00:00Z",
        "plugins": [{
            "id": verified.manifest.id,
            "name": verified.manifest.name,
            "versions": [{
                "version": verified.manifest.version,
                "sha256": hashlib.sha256(package).hexdigest(),
                "download_path": "/download",
                "revoked": False,
            }],
        }],
    }
    envelope = {
        "format": 1,
        "revision": "r1",
        "payload": payload,
        "signature": {
            "algorithm": "ed25519",
            "public_key": public,
            "signature": base64.b64encode(key.sign(canonical_json(payload))).decode("ascii"),
        },
    }

    class Runtime:
        config = {
            "storage": {"plugins_dir": str(tmp_path / "plugins")},
            "marketplace": {
                "catalog_public_key": public,
                "cache_path": str(tmp_path / "cache.json"),
            },
        }

    monkeypatch.setattr(
        plugin_market, "_request",
        lambda runtime, path: json.dumps(envelope).encode("utf-8") if path == "/catalog" else package,
    )
    monkeypatch.setattr(plugin_market, "access_token", lambda runtime: "token")
    monkeypatch.setattr(plugin_market, "ensure_plugin_environment", lambda *args: ())
    manager = PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=FakeProcess,
    )
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(plugin_market, "PluginTrustStore", lambda: PluginTrustStore(tmp_path / "trust.json"))
    plugin_market.install(Runtime(), verified.manifest.id, verified.manifest.version, trust=True)
    target = manager.packages_dir / verified.manifest.id
    marker = target / "old-version-marker"
    marker.write_text("old", encoding="utf-8")

    def explode(*args, **kwargs):
        raise RuntimeError("venv failed")

    monkeypatch.setattr(plugin_market, "extract_verified", explode)
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.install(Runtime(), verified.manifest.id, verified.manifest.version, trust=True)

    assert caught.value.code == "install_failed"
    assert marker.is_file()


def test_unconfigured_market_points_at_local_manual_install(monkeypatch, tmp_path):
    class Runtime:
        config = {"storage": {"plugins_dir": str(tmp_path / "plugins")}, "identity": {"url": ""}}

    monkeypatch.delenv("STORYIDE_MARKET_URL", raising=False)
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.base_url(Runtime())
    assert caught.value.code == "not_configured"
    assert "手动安装" in str(caught.value)
    assert "账号服务" not in str(caught.value)
