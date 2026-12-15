from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from backend.plugin_packages import canonical_json, fingerprint_of
from backend.plugin_trust import PluginTrustStore
from backend.plugins import PluginManager


class FakeProcess:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.notes_read_dir = kwargs.get("notes_read_dir")
        self.project_id = kwargs.get("project_id")
        self.running = False

    def start(self):
        self.running = True
        return {"protocol": 1, "name": "API Demo", "version": "1.0.0"}

    def stop(self):
        self.running = False

    def hook(self, name, **params):
        return {"handled": True, "result": params.get("content")}

    def route(self, **params):
        return {"status": 200, "headers": {"content-type": "application/json"}, "body": "e30="}


def _manifest() -> dict:
    return {
        "schema": 1,
        "id": "api_demo",
        "name": "API Demo",
        "version": "1.0.0",
        "entry": "plugin.main:Plugin",
        "publisher": "API Test Publisher",
        "description": "",
        "permissions": ["notes:read", "notes:write", "log"],
        "python": ">=3.11",
    }


def _signed_zip() -> bytes:
    manifest = _manifest()
    files = {"plugin/__init__.py": b"", "plugin/main.py": b"class Plugin:\n    pass\n"}
    key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode("ascii")
    payload = {
        "schema": 1,
        "manifest": manifest,
        "files": {path: hashlib.sha256(content).hexdigest() for path, content in files.items()},
    }
    signature = {
        "algorithm": "ed25519",
        "key_id": fingerprint_of(public_b64),
        "public_key": public_b64,
        "signature": base64.b64encode(key.sign(canonical_json(payload))).decode("ascii"),
        "signed_at": "2026-12-14T00:00:00+00:00",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        for path, content in files.items():
            archive.writestr(path, content)
        archive.writestr("signature.json", json.dumps(signature))
    return buffer.getvalue()


def _manager(tmp_path: Path) -> PluginManager:
    return PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=FakeProcess,
    )


def test_inspect_install_trust_and_uninstall_round_trip(monkeypatch, tmp_path):
    from backend import main
    from backend.http.routers import discovery as discovery_router

    manager = _manager(tmp_path)
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(discovery_router, "ensure_plugin_environment", lambda *args: ())
    blob = _signed_zip()
    client = TestClient(main.app)

    inspected = client.post(
        "/api/plugins/inspect",
        files={"file": ("demo.yxplugin", blob, "application/zip")},
    )
    assert inspected.status_code == 200, inspected.text
    report = inspected.json()
    assert report["manifest"]["id"] == "api_demo"
    assert report["trusted"] is False
    fingerprint = report["fingerprint"]

    refused = client.post(
        "/api/plugins/install",
        files={"file": ("demo.yxplugin", blob, "application/zip")},
        data={"fingerprint": fingerprint, "trust": "false"},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "untrusted_publisher"

    installed = client.post(
        "/api/plugins/install",
        files={"file": ("demo.yxplugin", blob, "application/zip")},
        data={"fingerprint": fingerprint, "trust": "true"},
    )
    assert installed.status_code == 200, installed.text
    assert installed.json()["installed"]["id"] == "api_demo"
    assert (tmp_path / "plugins" / "packages" / "api_demo" / "manifest.json").is_file()
    assert manager.trust_store.is_trusted(fingerprint, report["public_key"])

    listed = client.get("/api/plugins")
    assert [row["id"] for row in listed.json()["plugins"]] == ["api_demo"]

    removed = client.delete("/api/plugins/api_demo")
    assert removed.status_code == 200, removed.text
    assert not (tmp_path / "plugins" / "packages" / "api_demo").exists()
    assert client.get("/api/plugins").json()["plugins"] == []


def test_install_refuses_a_fingerprint_that_does_not_match(monkeypatch, tmp_path):
    from backend import main
    from backend.http.routers import discovery as discovery_router

    manager = _manager(tmp_path)
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(discovery_router, "ensure_plugin_environment", lambda *args: ())
    client = TestClient(main.app)

    response = client.post(
        "/api/plugins/install",
        files={"file": ("demo.yxplugin", _signed_zip(), "application/zip")},
        data={"fingerprint": "sha256:not-the-package", "trust": "true"},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "fingerprint_mismatch"


def test_inspect_rejects_a_tampered_package(monkeypatch, tmp_path):
    from backend import main
    from backend.http.routers import discovery as discovery_router

    manager = _manager(tmp_path)
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)
    blob = _signed_zip()
    with zipfile.ZipFile(io.BytesIO(blob)) as original:
        entries = {info.filename: original.read(info) for info in original.infolist()}
    entries["plugin/main.py"] = b"class Plugin:\n    raise SystemExit('tampered')\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)

    response = TestClient(main.app).post(
        "/api/plugins/inspect",
        files={"file": ("demo.yxplugin", buffer.getvalue(), "application/zip")},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_signature"


def _install_declared_plugin(tmp_path: Path, manager: PluginManager) -> PluginManager:
    package = tmp_path / "plugins" / "packages" / "api_demo"
    (package / "plugin").mkdir(parents=True)
    (package / "plugin" / "__init__.py").write_text("", encoding="utf-8")
    (package / "plugin" / "main.py").write_text("class Plugin:\n    pass\n", encoding="utf-8")
    manifest = {
        "schema": 2,
        "id": "api_demo",
        "name": "API Demo",
        "version": "1.0.0",
        "entry": "plugin.main:Plugin",
        "publisher": "API Test Publisher",
        "description": "",
        "permissions": ["ui:pages"],
        "python": ">=3.11",
        "contributes": {
            "pages": [{
                "id": "report",
                "title": "Review report",
                "nav": "workspace",
                "layout": {"kind": "markdown"},
            }],
            "settings": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "greeting": {"type": "string", "default": "hi"},
                        "limit": {"type": "integer", "minimum": 1, "default": 10},
                    },
                    "additionalProperties": False,
                }
            },
        },
    }
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    files = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*") if path.is_file()
    }
    (package / ".installed.json").write_text(json.dumps({
        "schema": 1, "manifest": manifest, "fingerprint": "sha256:test",
        "public_key": "key", "archive_sha256": "archive", "files": files,
    }), encoding="utf-8")
    manager.reload()
    return manager


def test_settings_are_declared_validated_and_persisted(monkeypatch, tmp_path):
    from backend import main
    from backend.http.routers import discovery as discovery_router

    manager = _install_declared_plugin(tmp_path, _manager(tmp_path))
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)
    client = TestClient(main.app)

    listed = client.get("/api/plugins").json()["plugins"][0]
    assert [page["id"] for page in listed["pages"]] == ["report"]
    assert listed["settings_schema"]["properties"]["greeting"]["default"] == "hi"

    initial = client.get("/api/plugins/api_demo/settings")
    assert initial.status_code == 200, initial.text
    assert initial.json()["values"] == {"greeting": "hi", "limit": 10}

    saved = client.put(
        "/api/plugins/api_demo/settings",
        json={"greeting": "hello", "limit": 20},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["values"] == {"greeting": "hello", "limit": 20}
    assert client.get("/api/plugins/api_demo/settings").json()["values"] == {
        "greeting": "hello", "limit": 20,
    }

    refused = client.put("/api/plugins/api_demo/settings", json={"limit": 0})
    assert refused.status_code == 400
    assert refused.json()["detail"]["code"] == "invalid_settings"


def test_iframe_documents_get_a_locked_down_csp(monkeypatch, tmp_path):
    from backend import main
    from backend.http.routers import discovery as discovery_router

    manager = _install_declared_plugin(tmp_path, _manager(tmp_path))
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)
    client = TestClient(main.app)

    response = client.get("/api/plugins/api_demo/pages/overview/index.html")

    assert response.status_code == 200
    csp = response.headers["content-security-policy"]
    assert "default-src 'none'" in csp
    assert "script-src 'unsafe-inline'" in csp
    assert "connect-src 'none'" in csp
    assert response.headers["cache-control"] == "no-store"


def test_market_proxy_lists_installed_state_and_installs(monkeypatch):
    from backend import main
    from backend import plugin_market
    from backend.http.routers import discovery as discovery_router

    class FakeManager:
        def get(self, plugin_id):
            return SimpleNamespace(manifest=SimpleNamespace(version="1.0.0"), enabled=True) if plugin_id == "note_stats" else None

        def list_plugins(self):
            return [{"id": "note_stats", "version": "1.0.0", "enabled": True}]

    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: FakeManager())
    monkeypatch.setattr(plugin_market, "fetch_catalog", lambda runtime: {
        "revision": "r1",
        "generated_at": "2026-12-14T00:00:00Z",
        "plugins": [{
            "id": "note_stats", "name": "Note Statistics",
            "versions": [{"version": "1.0.0"}],
        }],
    })
    monkeypatch.setattr(plugin_market, "install", lambda runtime, plugin_id, version, *, trust: {
        "id": plugin_id, "version": version or "1.0.0", "fingerprint": "sha256:abc",
    })
    client = TestClient(main.app)

    catalog = client.get("/api/plugins/market")
    assert catalog.status_code == 200
    assert catalog.json()["plugins"][0]["installed"] is True

    installed = client.post(
        "/api/plugins/market/install",
        json={"id": "note_stats", "version": "1.0.0", "trust": True},
    )
    assert installed.status_code == 200
    assert installed.json()["installed"]["fingerprint"] == "sha256:abc"
