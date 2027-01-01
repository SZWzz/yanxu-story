"""WP-11: pure declarative signed .yxplugin packages (runtime: "declarative")."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.plugin_packages import (
    MANIFEST_SCHEMAS,
    PluginPackageError,
    canonical_json,
    extract_verified,
    fingerprint_of,
    verify_package,
)
from backend.plugin_trust import PluginTrustStore
from backend.plugins import PluginManager, PluginRouteError


def _declarative_manifest(overrides: dict | None = None) -> dict:
    manifest = {
        "schema": 3,
        "runtime": "declarative",
        "id": "declarative_pack",
        "name": "Declarative Pack",
        "version": "1.0.0",
        "publisher": "Test Publisher",
        "description": "A declarative genre pack.",
        "permissions": [],
        "python": ">=3.11",
        "contributes": {
            "skills": [{"name": "short_story_flow", "path": "skills/short_story_flow/SKILL.md"}],
            "knowledge": [{"name": "trope_dict", "path": "knowledge/tropes.json"}],
        },
    }
    manifest.update(overrides or {})
    return manifest


def _signed_zip(
    manifest: dict,
    files: dict[str, bytes],
    *,
    private_key: Ed25519PrivateKey | None = None,
    include_signature: bool = True,
) -> bytes:
    key = private_key or Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(
        key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    ).decode("ascii")
    payload = {
        "schema": 1,
        "manifest": manifest,
        "files": {
            path: hashlib.sha256(content).hexdigest()
            for path, content in files.items()
            if path not in ("manifest.json", "signature.json")
        },
    }
    signature = {
        "algorithm": "ed25519",
        "key_id": fingerprint_of(public_b64),
        "public_key": public_b64,
        "signature": base64.b64encode(key.sign(canonical_json(payload))).decode("ascii"),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        for path, content in files.items():
            archive.writestr(path, content)
        if include_signature:
            archive.writestr("signature.json", json.dumps(signature))
    return buffer.getvalue()


def _declarative_files(extra: dict[str, bytes] | None = None) -> dict[str, bytes]:
    files = {
        "skills/short_story_flow/SKILL.md": "# 短篇生产流程\n\n先定钩子再写转折。\n".encode("utf-8"),
        "knowledge/tropes.json": json.dumps({"tropes": ["身份反转", "信息差"]}, ensure_ascii=False).encode("utf-8"),
        "NOTICE": b"Trope taxonomy adapted from upstream (MIT).\n",
    }
    if extra:
        files.update(extra)
    return files


def _manager(tmp_path: Path, *, process_factory=None) -> PluginManager:
    return PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=process_factory,
    )


def _install_declarative(manager: PluginManager, tmp_path: Path, manifest: dict | None = None):
    manifest = manifest or _declarative_manifest()
    key = Ed25519PrivateKey.generate()
    blob = _signed_zip(manifest, _declarative_files(), private_key=key)
    verified = verify_package(blob)
    manager.trust_store.trust(
        fingerprint=verified.fingerprint,
        publisher=verified.manifest.publisher,
        public_key=verified.public_key_b64,
    )
    target = manager.packages_dir / verified.manifest.id
    extract_verified(verified, target)
    manager.reload()
    return verified, target


def test_declarative_manifest_verifies_is_installed_and_runs_without_python_process(tmp_path):
    manifest = _declarative_manifest()
    blob = _signed_zip(manifest, _declarative_files())
    verified = verify_package(blob)
    assert verified.manifest.schema == 3
    assert verified.manifest.runtime == "declarative"
    assert verified.manifest.entry == ""
    assert verified.manifest.permissions == ()
    assert verified.manifest.as_dict()["runtime"] == "declarative"
    assert "skills/short_story_flow/SKILL.md" in verified.files
    assert "knowledge/tropes.json" in verified.files

    # Simulate Windows without AppContainer: sandbox is unavailable.
    class FailIfCalled:
        def __init__(self, **kwargs):
            raise AssertionError("Python subprocess runtime must not be created for declarative plugins")

    manager = _manager(tmp_path, process_factory=FailIfCalled)
    verified2, target = _install_declarative(manager, tmp_path, manifest)
    manager.enable_plugin("declarative_pack")

    plugin = manager.get("declarative_pack")
    assert plugin is not None
    assert plugin.enabled is True
    assert plugin.process is None
    described = manager.describe(plugin)
    assert described["runtime"] == "declarative"
    assert described["status"] == "running"
    assert described["error"] is None
    # No python venv was created for a declarative plugin.
    assert not (manager.data_dir / "declarative_pack" / "venv").exists()
    # Read-only mounted skills/knowledge are exposed for the host.
    assert described["mounted_skills"]
    assert described["mounted_knowledge"]


def test_declarative_install_does_not_require_plugin_environment_but_python_does(monkeypatch, tmp_path):
    from backend import main
    from backend.http.routers import discovery as discovery_router

    manager = _manager(tmp_path)
    monkeypatch.setattr(discovery_router, "get_plugin_manager", lambda: manager)
    called = {"env": 0}

    def ensure_env(package_dir, data_dir):
        called["env"] += 1
        # Declarative packages must never need a venv; python packages go through the env owner.
        if (Path(package_dir) / "manifest.json").is_file():
            manifest = json.loads((Path(package_dir) / "manifest.json").read_text(encoding="utf-8"))
            if manifest.get("runtime") == "declarative":
                raise AssertionError("declarative install must not create python venv")
        return ()

    monkeypatch.setattr("backend.plugin_installation.ensure_plugin_environment", ensure_env)
    from fastapi.testclient import TestClient

    blob = _signed_zip(_declarative_manifest(), _declarative_files())
    inspected = TestClient(main.app).post(
        "/api/plugins/inspect",
        files={"file": ("declarative.yxplugin", blob, "application/zip")},
    )
    assert inspected.status_code == 200, inspected.text
    report = inspected.json()
    assert report["manifest"]["runtime"] == "declarative"
    installed = TestClient(main.app).post(
        "/api/plugins/install",
        files={"file": ("declarative.yxplugin", blob, "application/zip")},
        data={"fingerprint": report["fingerprint"], "trust": "true"},
    )
    assert installed.status_code == 200, installed.text
    assert installed.json()["installed"]["runtime"] == "declarative"
    assert called["env"] == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"entry": "plugin.main:Plugin"},
        {"permissions": ["notes:write"]},
        {"permissions": ["network"]},
        {"permissions": ["provider:read"]},
        {"permissions": ["agent:tools"]},
        {"permissions": ["storage"]},
        {"permissions": ["notes:read"]},
        {"runtime": "python"},
    ],
)
def test_declarative_rejects_entry_code_and_write_network_permissions(overrides):
    manifest = _declarative_manifest(overrides)
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest, _declarative_files()))
    if overrides.get("runtime") == "python":
        # runtime python without entry is an invalid python manifest, not a declarative one.
        assert caught.value.code in {"invalid_manifest", "entry_missing", "invalid_declarative_plugin"}
    else:
        assert caught.value.code in {"invalid_declarative_plugin", "invalid_manifest"}


@pytest.mark.parametrize(
    "path, content",
    [
        ("plugin/main.py", b"class Plugin:\n    pass\n"),
        ("wheels/demo-1.0.0-py3-none-any.whl", b"PK\x03\x04"),
        ("skills/short_story_flow/run.js", b"console.log('x')"),
        ("knowledge/evil.py", b"print('x')"),
        ("skills/short_story_flow/run.sh", b"echo hi"),
        ("knowledge/tool.mjs", b"export default 1;"),
    ],
)
def test_declarative_rejects_code_files_and_wheels_and_unsafe_suffixes(path, content):
    manifest = _declarative_manifest()
    files = _declarative_files({path: content})
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest, files))
    assert caught.value.code in {"invalid_declarative_plugin", "unsafe_path", "executable_not_allowed"}


def test_declarative_rejects_hidden_files_symlinks_and_traversal(tmp_path):
    manifest = _declarative_manifest()
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest, _declarative_files({"skills/.hidden.md": b"x"})))
    assert caught.value.code in {"unsafe_path", "invalid_declarative_plugin"}

    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest, _declarative_files({"../escape.md": b"x"})))
    assert caught.value.code == "unsafe_path"

    # Symlink member inside declarative skills.
    blob = _signed_zip(manifest, _declarative_files())
    entries = {}
    with zipfile.ZipFile(io.BytesIO(blob)) as source:
        entries = {info.filename: source.read(info) for info in source.infolist()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777 << 16) if name == "skills/short_story_flow/SKILL.md" else 0
            archive.writestr(info, data)
    with pytest.raises(PluginPackageError) as caught:
        verify_package(buffer.getvalue())
    assert caught.value.code in {"unsafe_path", "invalid_signature"}


def test_tampering_a_skill_or_knowledge_byte_after_signing_fails_ed25519_verification():
    manifest = _declarative_manifest()
    blob = _signed_zip(manifest, _declarative_files())
    with zipfile.ZipFile(io.BytesIO(blob)) as original:
        entries = {info.filename: original.read(info) for info in original.infolist()}
    for target in ("skills/short_story_flow/SKILL.md", "knowledge/tropes.json"):
        tampered = dict(entries)
        tampered[target] = tampered[target] + b" "
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in tampered.items():
                archive.writestr(name, content)
        with pytest.raises(PluginPackageError) as caught:
            verify_package(buffer.getvalue())
        assert caught.value.code == "invalid_signature", target


def test_python_runtime_package_still_refuses_to_start_when_sandbox_unavailable(tmp_path, monkeypatch):
    from backend.plugin_sandbox import confinement
    from backend.plugin_sandbox.runtime import PluginProcess, PluginProcessError

    monkeypatch.setattr(confinement.sys, "platform", "win32")
    monkeypatch.setattr(confinement, "_windows_issue", lambda: "Windows AppContainer 拒绝创建")
    monkeypatch.setattr(confinement.sys, "frozen", False, raising=False)
    # A python runtime package installed on disk; manager tries to start a real PluginProcess.
    plugins = tmp_path / "plugins"
    package = plugins / "packages" / "py_plugin"
    (package / "plugin").mkdir(parents=True)
    manifest = {
        "schema": 2,
        "id": "py_plugin",
        "name": "Py Plugin",
        "version": "1.0.0",
        "entry": "plugin.main:Plugin",
        "publisher": "Test",
        "permissions": [],
    }
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (package / "plugin" / "main.py").write_text("class Plugin:\n    pass\n", encoding="utf-8")
    files = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in package.rglob("*")
        if path.is_file()
    }
    (package / ".installed.json").write_text(
        json.dumps({"schema": 1, "manifest": manifest, "fingerprint": "sha256:test", "files": files}),
        encoding="utf-8",
    )
    manager = PluginManager(str(plugins), trust_store=PluginTrustStore(tmp_path / "trust.json"))
    assert manager.get("py_plugin") is not None
    try:
        manager.enable_plugin("py_plugin")
    except PluginProcessError as exc:
        assert exc.code in {"windows_appcontainer_unavailable", "sandbox_unavailable"}
    plugin = manager.get("py_plugin")
    assert plugin is not None
    assert plugin.process is None
    # Sandbox unavailable leaves the plugin explicitly without a running process (never unsandboxed).
    assert plugin.error is not None
    assert plugin.circuit_open is True or plugin.process is None


def test_manifest_schema_3_is_accepted_and_legacy_schemas_preserved():
    assert {1, 2, 3} <= set(MANIFEST_SCHEMAS)
    # Schema 1/2 declarative runtime field is ignored/default python and still valid when entry provided.
    legacy = {
        "schema": 2,
        "id": "legacy_py",
        "name": "Legacy",
        "version": "1.0.0",
        "entry": "plugin.main:Plugin",
        "publisher": "Test",
        "permissions": [],
    }
    verified = verify_package(_signed_zip(legacy, {"plugin/main.py": b"class Plugin:\n    pass\n"}))
    assert verified.manifest.schema == 2
    assert verified.manifest.runtime == "python"


def test_plugin_market_install_skips_venv_for_declarative_plugin(monkeypatch, tmp_path):
    from backend import plugin_market

    blob = _signed_zip(_declarative_manifest(), _declarative_files())
    digest = hashlib.sha256(blob).hexdigest()
    manager = _manager(tmp_path)
    monkeypatch.setattr(plugin_market, "get_plugin_manager", lambda: manager)
    monkeypatch.setattr(
        plugin_market,
        "fetch_catalog",
        lambda _runtime: {
            "plugins": [
                {
                    "id": "declarative_pack",
                    "versions": [
                        {
                            "version": "1.0.0",
                            "download_path": "/plugins/declarative_pack-1.0.0.yxplugin",
                            "sha256": digest,
                        }
                    ],
                }
            ]
        },
    )
    monkeypatch.setattr(plugin_market, "_request", lambda _runtime, _path: blob)
    monkeypatch.setattr(
        "backend.plugin_installation.ensure_plugin_environment",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("must not create venv for declarative plugin")),
    )

    monkeypatch.setattr("backend.plugin_sandbox.confinement.sandbox_availability",
                        lambda: {"sandbox_available": False})
    installed = plugin_market.install(
        None, "declarative_pack", trust=True, fingerprint=verify_package(blob).fingerprint, archive_sha256=digest,
    )
    assert installed["id"] == "declarative_pack"
    assert manager.get("declarative_pack") is not None
    assert manager.get("declarative_pack").enabled is True
