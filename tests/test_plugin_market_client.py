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


@pytest.mark.parametrize(("problem", "code"), [
    ("wrong_version", "package_mismatch"),
    ("missing_fingerprint", "fingerprint_mismatch"),
    ("other_publisher", "fingerprint_mismatch"),
    ("python_as_content", "sandbox_unavailable"),
])
def test_market_verifies_the_download_before_changing_trust_or_installation(
    tmp_path, monkeypatch, problem, code
):
    from backend.plugin_packages import verify_package
    from backend.plugin_sandbox import confinement
    from backend.plugin_trust import PluginTrustStore
    from backend.plugins import PluginManager
    from tests.test_plugin_install_api import FakeProcess, _signed_zip

    package = _signed_zip()
    verified = verify_package(package)
    trust_store = PluginTrustStore(tmp_path / "trust.json")
    manager = PluginManager(tmp_path / "plugins", trust_store=trust_store, process_factory=FakeProcess)
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(plugin_market, "_request", lambda *_: package)
    built = []
    monkeypatch.setattr("backend.plugin_installation.ensure_plugin_environment", lambda *args: built.append(args))
    version = "2.0.0" if problem == "wrong_version" else verified.manifest.version
    plugin_id = verified.manifest.id
    monkeypatch.setattr(plugin_market, "fetch_catalog", lambda _: {"plugins": [{
        "id": plugin_id,
        "versions": [{"version": version, "runtime": "declarative", "download_path": "/test"}],
    }]})
    monkeypatch.setattr(confinement, "sandbox_availability", lambda: {
        "sandbox_available": problem != "python_as_content", "sandbox_unavailable_reason": "不可用",
    })
    options = {}
    if problem != "missing_fingerprint":
        options["fingerprint"] = "unexpected" if problem == "other_publisher" else verified.fingerprint
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.install(None, plugin_id, version, trust=True, **options)
    assert caught.value.code == code
    assert not trust_store.is_trusted(verified.fingerprint, verified.public_key_b64)
    assert not (manager.packages_dir / plugin_id).exists()
    assert not built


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
    monkeypatch.setattr("backend.plugin_installation.ensure_plugin_environment", lambda *args: ())
    manager = PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=FakeProcess,
    )
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr("backend.plugin_sandbox.confinement.sandbox_availability",
                        lambda: {"sandbox_available": True})

    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.install(Runtime(), verified.manifest.id, verified.manifest.version, trust=False)
    assert caught.value.code == "untrusted_publisher"
    assert caught.value.detail["archive_sha256"] == verified.archive_sha256
    assert caught.value.detail["permissions"] == list(verified.manifest.permissions)

    result = plugin_market.install(
        Runtime(), verified.manifest.id, verified.manifest.version, trust=True,
        fingerprint=verified.fingerprint, archive_sha256=verified.archive_sha256,
    )
    assert result["version"] == verified.manifest.version
    assert manager.get(verified.manifest.id) is not None
    assert manager.get(verified.manifest.id).enabled is True


@pytest.mark.parametrize("failure", ["extract", "start", "dependencies"])
def test_a_failed_update_restores_the_previous_install(tmp_path, monkeypatch, failure):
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
    monkeypatch.setattr("backend.plugin_installation.ensure_plugin_environment", lambda *args: ())
    manager = PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=FakeProcess,
    )
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr("backend.plugin_sandbox.confinement.sandbox_availability",
                        lambda: {"sandbox_available": True})
    plugin_market.install(
        Runtime(), verified.manifest.id, verified.manifest.version, trust=True,
        fingerprint=verified.fingerprint, archive_sha256=verified.archive_sha256,
    )
    target = manager.packages_dir / verified.manifest.id
    marker = target / "old-version-marker"
    marker.write_text("old", encoding="utf-8")
    data = manager.get(verified.manifest.id).data_dir
    dependency = data / "venv" / "old.txt"
    dependency.parent.mkdir(parents=True)
    dependency.write_text("old dependency", encoding="utf-8")
    user_file = data / "storage" / "bookmark.txt"
    user_file.parent.mkdir()
    user_file.write_text("书签", encoding="utf-8")

    def install_dependencies(_, directory):
        new = directory / "venv"
        new.mkdir(parents=True, exist_ok=True)
        (new / "old.txt").write_text("new dependency", encoding="utf-8")
        (new / "added.txt").write_text("new module", encoding="utf-8")
        if failure == "dependencies":
            raise RuntimeError("cannot install dependency")

    monkeypatch.setattr("backend.plugin_installation.ensure_plugin_environment", install_dependencies)
    manager.disable_plugin(verified.manifest.id)

    def explode(*args, **kwargs):
        raise RuntimeError("venv failed")

    if failure == "extract":
        monkeypatch.setattr("backend.plugin_installation.extract_verified", explode)
    else:
        monkeypatch.setattr(manager, "enable_plugin", lambda *_: {
            "enabled": True, "status": "error", "error": "启动失败",
        })
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.install(
            Runtime(), verified.manifest.id, verified.manifest.version, trust=True,
            fingerprint=verified.fingerprint, archive_sha256=verified.archive_sha256,
        )

    assert caught.value.code == "install_failed"
    assert marker.is_file()
    assert dependency.read_text(encoding="utf-8") == "old dependency"
    assert not (dependency.parent / "added.txt").exists()
    assert user_file.read_text(encoding="utf-8") == "书签"
    assert not manager.get(verified.manifest.id).enabled
    manager.reload()
    assert not manager.get(verified.manifest.id).enabled


def test_unconfigured_market_points_at_local_manual_install(monkeypatch, tmp_path):
    class Runtime:
        config = {"storage": {"plugins_dir": str(tmp_path / "plugins")}, "identity": {"url": ""}}

    monkeypatch.delenv("STORYIDE_MARKET_URL", raising=False)
    with pytest.raises(plugin_market.MarketplaceError) as caught:
        plugin_market.base_url(Runtime())
    assert caught.value.code == "not_configured"
    assert "手动安装" in str(caught.value)
    assert "账号服务" not in str(caught.value)


@pytest.mark.parametrize("problem", ["runtime", "fingerprint", "permissions"])
def test_catalog_cannot_misrepresent_verified_package(tmp_path, monkeypatch, problem):
    from backend.plugin_packages import verify_package
    from backend.plugin_trust import PluginTrustStore
    from backend.plugins import PluginManager
    from tests.test_plugin_install_api import FakeProcess, _signed_zip

    package = _signed_zip()
    verified = verify_package(package)
    trust = PluginTrustStore(tmp_path / "trust.json")
    manager = PluginManager(tmp_path / "plugins", trust_store=trust, process_factory=FakeProcess)
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(plugin_market, "_request", lambda *_: package)
    monkeypatch.setattr(plugin_market, "require_runtime", lambda **_: None)
    row = {"version": verified.manifest.version, "download_path": "/test"}
    catalog = {"id": verified.manifest.id, "versions": [row]}
    if problem == "fingerprint":
        catalog["publisher_fingerprint"] = "sha256:other"
    elif problem == "permissions":
        row["permissions"] = ["network", "provider:read"]
    else:
        row["runtime"] = "declarative"
    monkeypatch.setattr(plugin_market, "fetch_catalog", lambda _: {"plugins": [catalog]})
    with pytest.raises(plugin_market.MarketplaceError) as error:
        plugin_market.install(None, verified.manifest.id)
    assert error.value.code == "package_mismatch"
    assert not trust.is_trusted(verified.fingerprint, verified.public_key_b64)
    assert not manager.list_plugins()


def test_market_shows_verified_permissions_even_for_trusted_publisher(tmp_path, monkeypatch):
    from backend.plugin_packages import verify_package
    from backend.plugin_trust import PluginTrustStore
    from backend.plugins import PluginManager
    from tests.test_plugin_install_api import FakeProcess, _signed_zip

    package = _signed_zip()
    verified = verify_package(package)
    trust = PluginTrustStore(tmp_path / "trust.json")
    trust.trust(fingerprint=verified.fingerprint, publisher="Demo", public_key=verified.public_key_b64)
    manager = PluginManager(tmp_path / "plugins", trust_store=trust, process_factory=FakeProcess)
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(plugin_market, "_request", lambda *_: package)
    monkeypatch.setattr(plugin_market, "require_runtime", lambda **_: None)
    monkeypatch.setattr(plugin_market, "fetch_catalog", lambda _: {"plugins": [{
        "id": verified.manifest.id,
        "versions": [{"version": verified.manifest.version, "download_path": "/test"}],
    }]})
    with pytest.raises(plugin_market.MarketplaceError) as review:
        plugin_market.install(None, verified.manifest.id)
    assert review.value.code == "review_required"
    assert review.value.detail["permissions"] == list(verified.manifest.permissions)
    assert review.value.detail["runtime"] == "python"
    assert review.value.detail["archive_sha256"] == verified.archive_sha256
    assert not manager.list_plugins()
    with pytest.raises(plugin_market.MarketplaceError) as changed:
        plugin_market.install(None, verified.manifest.id, fingerprint=verified.fingerprint, archive_sha256="0" * 64)
    assert changed.value.code == "package_mismatch"
    assert not manager.list_plugins()
    plugin_market.install(
        None, verified.manifest.id, fingerprint=verified.fingerprint, archive_sha256=verified.archive_sha256
    )
    assert manager.get(verified.manifest.id).enabled


def test_upgrade_cannot_switch_the_installed_publisher(tmp_path, monkeypatch):
    from backend.plugin_packages import verify_package
    from backend.plugin_trust import PluginTrustStore
    from backend.plugins import PluginManager
    from tests.test_plugin_install_api import FakeProcess, _signed_zip

    trust = PluginTrustStore(tmp_path / "trust.json")
    manager = PluginManager(tmp_path / "plugins", trust_store=trust, process_factory=FakeProcess)
    first = verify_package(_signed_zip())
    trust.trust(fingerprint=first.fingerprint, publisher=first.manifest.publisher, public_key=first.public_key_b64)
    manager.install_verified(first)
    original = manager.get(first.manifest.id)
    package = _signed_zip()
    second = verify_package(package)
    assert first.fingerprint != second.fingerprint
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(plugin_market, "_request", lambda *_: package)
    monkeypatch.setattr(plugin_market, "require_runtime", lambda **_: None)
    monkeypatch.setattr(plugin_market, "fetch_catalog", lambda _: {"plugins": [{
        "id": second.manifest.id,
        "versions": [{"version": second.manifest.version, "download_path": "/test"}],
    }]})
    try:
        with pytest.raises(plugin_market.MarketplaceError) as error:
            plugin_market.install(None, second.manifest.id, trust=True,
                                  fingerprint=second.fingerprint, archive_sha256=second.archive_sha256)
        assert error.value.code == "publisher_changed"
        assert not trust.is_trusted(second.fingerprint, second.public_key_b64)
        assert manager.get(first.manifest.id) is original and original.running
    finally:
        manager.stop_all()
