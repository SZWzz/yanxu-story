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
    PluginPackageError,
    canonical_json,
    extract_verified,
    fingerprint_of,
    verify_package,
)
from backend.plugin_trust import PluginTrustStore
from child_process import run_python_child
from private_file import assert_private_file

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_default_plugin_trust_store_is_scoped_to_the_test(tmp_path):
    # A generated publisher key must never enter the author's trust registry.
    assert PluginTrustStore().path.is_relative_to(tmp_path)


def _manifest(overrides: dict | None = None) -> dict:
    manifest = {
        "schema": 1,
        "id": "demo_plugin",
        "name": "Demo Plugin",
        "version": "1.2.3",
        "entry": "plugin.main:Plugin",
        "publisher": "Test Publisher",
        "description": "A plugin used by tests.",
        "permissions": ["notes:read", "notes:write", "log"],
        "python": ">=3.11",
    }
    manifest.update(overrides or {})
    return manifest


def _signed_zip(
    *,
    manifest: dict | None = None,
    files: dict[str, bytes] | None = None,
    private_key: Ed25519PrivateKey | None = None,
    include_signature: bool = True,
) -> bytes:
    manifest = manifest or _manifest()
    files = files if files is not None else {"plugin/main.py": b"class Plugin:\n    pass\n"}
    key = private_key or Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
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
        "signed_at": "2026-12-14T00:00:00+00:00",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for path, content in files.items():
            archive.writestr(path, content)
        if include_signature:
            archive.writestr("signature.json", json.dumps(signature))
    return buffer.getvalue()


def test_verifies_a_signed_package_and_exposes_manifest_and_fingerprint():
    key = Ed25519PrivateKey.generate()
    blob = _signed_zip(private_key=key)

    verified = verify_package(blob)

    assert verified.manifest.id == "demo_plugin"
    assert verified.manifest.permissions == ("notes:read", "notes:write", "log")
    assert verified.fingerprint.startswith("sha256:")
    assert verified.files["plugin/main.py"] == hashlib.sha256(
        b"class Plugin:\n    pass\n"
    ).hexdigest()
    assert verified.archive_sha256 == hashlib.sha256(blob).hexdigest()


def test_rejects_code_changed_after_signing():
    signed = _signed_zip()
    with zipfile.ZipFile(io.BytesIO(signed)) as original:
        entries = {info.filename: original.read(info) for info in original.infolist()}
    entries["plugin/main.py"] = b"class Plugin:\n    raise SystemExit('tampered')\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)

    with pytest.raises(PluginPackageError) as caught:
        verify_package(buffer.getvalue())

    assert caught.value.code == "invalid_signature"


def test_rejects_a_package_without_a_signature():
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(include_signature=False))
    assert caught.value.code == "missing_signature"


def test_rejects_zip_slip_paths():
    signed = _signed_zip()
    with zipfile.ZipFile(io.BytesIO(signed)) as original:
        entries = {info.filename: original.read(info) for info in original.infolist()}
    entries["../evil.py"] = b"print('escape')"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)

    with pytest.raises(PluginPackageError) as caught:
        verify_package(buffer.getvalue())
    assert caught.value.code == "unsafe_path"


def test_rejects_unknown_permissions():
    with pytest.raises(PluginPackageError) as caught:
        verify_package(
            _signed_zip(manifest=_manifest({"permissions": ["notes:read", "filesystem"]}))
        )
    assert caught.value.code == "unknown_permission"


def test_write_permission_requires_read():
    with pytest.raises(PluginPackageError) as caught:
        verify_package(
            _signed_zip(manifest=_manifest({"permissions": ["notes:write"]}))
        )
    assert caught.value.code == "invalid_manifest"


def test_rejects_an_entry_that_is_not_in_the_archive():
    with pytest.raises(PluginPackageError) as caught:
        verify_package(
            _signed_zip(
                manifest=_manifest({"entry": "plugin.missing:Plugin"}),
                files={"plugin/main.py": b"class Plugin:\n    pass\n"},
            )
        )
    assert caught.value.code == "entry_missing"


def test_extract_installs_once_and_refuses_to_overwrite(tmp_path):
    verified = verify_package(_signed_zip())
    target = tmp_path / "packages" / "demo_plugin"

    metadata = extract_verified(verified, target)

    assert (target / "plugin" / "main.py").is_file()
    assert json.loads((target / ".installed.json").read_text(encoding="utf-8"))["fingerprint"] == (
        verified.fingerprint
    )
    assert metadata["manifest"]["id"] == "demo_plugin"
    with pytest.raises(PluginPackageError) as caught:
        extract_verified(verified, target)
    assert caught.value.code == "already_installed"


def test_trust_store_pins_a_key_once_and_persists_it(tmp_path):
    key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode("ascii")
    fingerprint = fingerprint_of(public_b64)
    store = PluginTrustStore(tmp_path / "trust.json")

    assert store.is_trusted(fingerprint, public_b64) is False
    store.trust(fingerprint=fingerprint, publisher="Test Publisher", public_key=public_b64)

    reloaded = PluginTrustStore(tmp_path / "trust.json")
    assert reloaded.is_trusted(fingerprint, public_b64) is True
    assert reloaded.get(fingerprint).publisher == "Test Publisher"
    assert_private_file(tmp_path / "trust.json")

    assert reloaded.revoke(fingerprint) is True
    assert PluginTrustStore(tmp_path / "trust.json").is_trusted(fingerprint, public_b64) is False


def test_trust_store_refuses_a_different_key_for_the_same_fingerprint(tmp_path):
    store = PluginTrustStore(tmp_path / "trust.json")
    store.trust(fingerprint="sha256:abc", publisher="A", public_key="key-a")

    with pytest.raises(ValueError):
        store.trust(fingerprint="sha256:abc", publisher="B", public_key="key-b")


def test_signing_cli_cannot_replace_an_existing_publisher_key(tmp_path):
    key_path = tmp_path / "publisher.json"
    key_path.write_text("keep existing key", encoding="utf-8")
    result = run_python_child(["scripts/sign_plugin.py", "keygen", "--out", str(key_path)])
    assert key_path.read_text(encoding="utf-8") == "keep existing key"
    assert result.returncode != 0
    assert "已存在" in result.stderr
    assert list(tmp_path.iterdir()) == [key_path]


@pytest.mark.parametrize("mistake", [
    "inside_source", "copied_key", "previous_key", "output_is_key", "output_is_code", "linked_output",
])
def test_signing_cli_protects_private_input_and_source(tmp_path, mistake):
    source = tmp_path / "demo"
    module = source / "plugin" / "main.py"
    module.parent.mkdir(parents=True)
    module.write_text("class Plugin:\n    pass\n", encoding="utf-8")
    (source / "manifest.json").write_text(json.dumps(_manifest()), encoding="utf-8")
    key = (module.parent if mistake == "inside_source" else tmp_path) / "publisher.json"
    result = run_python_child(["scripts/sign_plugin.py", "keygen", "--out", str(key)])
    assert result.returncode == 0, result.stderr
    key_bytes = key.read_bytes()
    if mistake == "copied_key":
        (module.parent / "copy.json").write_bytes(key_bytes)
    if mistake == "previous_key":
        previous = run_python_child([
            "scripts/sign_plugin.py", "keygen", "--out", str(module.parent / "old-key.json"),
        ])
        assert previous.returncode == 0, previous.stderr
    output = {"output_is_key": key, "output_is_code": module}.get(mistake, tmp_path / "demo.yxplugin")
    if mistake == "linked_output":
        output.hardlink_to(module)
    packed = run_python_child([
        "scripts/sign_plugin.py", "pack", str(source), "--key", str(key), "--out", str(output),
    ])
    assert packed.returncode != 0
    assert "私钥" in packed.stderr or "覆盖" in packed.stderr
    assert json.loads(key_bytes)["private_key"] not in packed.stdout + packed.stderr
    if mistake == "linked_output":
        assert output.samefile(module)
    else:
        assert not (tmp_path / "demo.yxplugin").exists()
    assert key.read_bytes() == key_bytes
    assert module.read_text(encoding="utf-8") == "class Plugin:\n    pass\n"


def test_signing_cli_round_trip(tmp_path):
    key_path = tmp_path / "publisher.json"
    keygen = run_python_child(
        ["scripts/sign_plugin.py", "keygen", "--out", str(key_path)], cwd=REPO_ROOT
    )
    assert keygen.returncode == 0, keygen.stderr
    assert key_path.exists()
    assert_private_file(key_path)

    source = tmp_path / "demo"
    (source / "plugin").mkdir(parents=True)
    (source / "plugin" / "main.py").write_text("class Plugin:\n    pass\n", encoding="utf-8")
    (source / "manifest.json").write_text(
        json.dumps(_manifest(), ensure_ascii=False), encoding="utf-8"
    )
    package = tmp_path / "demo.yxplugin"
    packed = run_python_child(
        [
            "scripts/sign_plugin.py", "pack", str(source),
            "--key", str(key_path), "--out", str(package),
        ],
        cwd=REPO_ROOT,
    )
    assert packed.returncode == 0, packed.stderr
    assert package.exists()

    inspected = run_python_child(
        ["scripts/sign_plugin.py", "inspect", str(package)], cwd=REPO_ROOT
    )
    assert inspected.returncode == 0, inspected.stderr
    report = json.loads(inspected.stdout)
    assert report["manifest"]["id"] == "demo_plugin"
    assert report["fingerprint"].startswith("sha256:")


def _tool(**overrides):
    tool = {
        "name": "count_words",
        "title": "Count words",
        "description": "Count words in the supplied text.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        "access": "read",
        "risk": "low",
        "timeout_seconds": 5,
    }
    tool.update(overrides)
    return tool


def _v2_manifest(tools, permissions=("agent:tools",)):
    return _manifest({
        "schema": 2,
        "permissions": list(permissions),
        "contributes": {"tools": tools},
    })


def test_manifest_v2_carries_read_only_agent_tools():
    verified = verify_package(_signed_zip(manifest=_v2_manifest([_tool()])))

    assert verified.manifest.schema == 2
    assert [tool.name for tool in verified.manifest.tools] == ["count_words"]
    tool = verified.manifest.tools[0]
    assert tool.access == "read"
    assert tool.risk == "low"
    assert tool.timeout_seconds == 5
    assert tool.input_schema["required"] == ["text"]


@pytest.mark.parametrize("overrides, code", [
    ({"name": "Bad-Name"}, "invalid_manifest"),
    ({"input_schema": {"type": "string"}}, "invalid_manifest"),
    ({"access": "write"}, "invalid_manifest"),
    ({"risk": "high"}, "invalid_manifest"),
    ({"requires_approval": True}, "invalid_manifest"),
    ({"timeout_seconds": 60}, "invalid_manifest"),
    ({"description": ""}, "invalid_manifest"),
])
def test_manifest_v2_rejects_unsafe_or_malformed_tools(overrides, code):
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=_v2_manifest([_tool(**overrides)])))
    assert caught.value.code == code


def test_tools_require_the_agent_tools_permission():
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=_v2_manifest([_tool()], permissions=("log",))))
    assert caught.value.code == "invalid_manifest"
    assert "agent:tools" in str(caught.value)


def test_schema_1_cannot_smuggle_contributes():
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=_manifest({
            "schema": 1,
            "contributes": {"tools": [_tool()]},
        })))
    assert caught.value.code == "invalid_manifest"


def test_duplicate_tool_names_are_rejected():
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=_v2_manifest([_tool(), _tool()])))
    assert caught.value.code == "invalid_manifest"


def _page(**overrides):
    page = {
        "id": "dashboard",
        "title": "Dashboard",
        "nav": "workspace",
        "layout": {"kind": "dashboard"},
        "permissions": ["notes:read"],
    }
    page.update(overrides)
    return page


def test_manifest_v2_carries_pages_and_settings():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {
            "pages": [_page()],
            "settings": {
                "schema": {
                    "type": "object",
                    "properties": {"greeting": {"type": "string", "default": "hi"}},
                    "additionalProperties": False,
                }
            },
        },
    })
    verified = verify_package(_signed_zip(manifest=manifest))

    [page] = verified.manifest.pages
    assert page.id == "dashboard"
    assert page.nav == "workspace"
    assert page.layout["kind"] == "dashboard"
    assert verified.manifest.settings_schema["properties"]["greeting"]["default"] == "hi"


@pytest.mark.parametrize("overrides, code", [
    ({"id": "Bad id"}, "invalid_manifest"),
    ({"layout": {"kind": "react"}}, "invalid_manifest"),
    ({"nav": "sidebar"}, "invalid_manifest"),
    ({"permissions": ["unknown"]}, "invalid_manifest"),
])
def test_pages_reject_malformed_declarations(overrides, code):
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {"pages": [_page(**overrides)]},
    })
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=manifest))
    assert caught.value.code == code


def test_pages_can_target_the_settings_surface_instead_of_the_workspace():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {"pages": [_page(nav="settings")]},
    })

    verified = verify_package(_signed_zip(manifest=manifest))

    assert verified.manifest.pages[0].nav == "settings"


def test_pages_require_ui_pages_permission():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["log"],
        "contributes": {"pages": [_page()]},
    })
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=manifest))
    assert "ui:pages" in str(caught.value)


def test_settings_schema_must_be_an_object():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {"settings": {"schema": {"type": "string"}}},
    })
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=manifest))
    assert caught.value.code == "invalid_manifest"


@pytest.mark.parametrize("member", [
    "plugin/readme:backup", "plugin/trailing.", "plugin/nul.txt", "plugin/MAIN.py",
    "plugin/main.py ", "plugin/aux/module.json",
])
def test_signed_files_must_have_distinct_portable_names(member):
    archive = _signed_zip(files={"plugin/main.py": b"class Plugin: pass", member: b"auxiliary"})
    with pytest.raises(PluginPackageError) as error:
        verify_package(archive)
    assert error.value.code in {"duplicate_entry", "unsafe_path"}


def test_reserved_device_cannot_be_a_plugin_directory():
    with pytest.raises(PluginPackageError, match="id"):
        verify_package(_signed_zip(manifest=_manifest({"id": "con"})))


def test_iframe_pages_require_a_relative_entry():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {"pages": [_page(
            id="overview",
            layout={"kind": "iframe", "entry": "pages/overview/index.html"},
        )]},
    })
    verified = verify_package(_signed_zip(manifest=manifest))
    assert verified.manifest.pages[0].layout == {
        "kind": "iframe", "entry": "pages/overview/index.html",
    }

    for entry in ("/etc/passwd", "../outside.html"):
        bad = _manifest({
            "schema": 2,
            "permissions": ["ui:pages"],
            "contributes": {"pages": [_page(
                id="overview", layout={"kind": "iframe", "entry": entry},
            )]},
        })
        with pytest.raises(PluginPackageError):
            verify_package(_signed_zip(manifest=bad))


def test_the_shared_sdk_is_the_verification_authority(monkeypatch):
    import backend.plugin_packages as packages
    from yanxu_plugin_sdk import PackageError as SdkPackageError

    def refuse(blob):
        raise SdkPackageError("invalid_signature", "sdk refused")

    monkeypatch.setattr(packages, "sdk_verify_package", refuse)
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip())
    assert caught.value.code == "invalid_signature"
    assert "sdk refused" in str(caught.value)


def test_provider_read_permission_is_accepted_by_the_host_and_its_sdk():
    manifest = _manifest({"permissions": ["network", "log", "provider:read"]})

    verified = verify_package(_signed_zip(manifest=manifest))

    assert verified.manifest.permissions == ("network", "log", "provider:read")


def _slot(**overrides):
    slot = {
        "id": "quota_dock",
        "slot": "composer.dock",
        "title": "额度",
        "layout": {"kind": "readout", "route": "/dock"},
        "permissions": [],
    }
    slot.update(overrides)
    return slot


def test_manifest_v2_carries_ui_slots_for_existing_host_pages():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {
            "settings": {
                "schema": {
                    "type": "object",
                    "properties": {"dock_enabled": {"type": "boolean", "default": True}},
                    "additionalProperties": False,
                }
            },
            "slots": [
                _slot(),
                _slot(
                    id="quota_options",
                    slot="settings.section",
                    title="Command Code 额度",
                    layout={"kind": "settings"},
                ),
            ],
        },
    })
    verified = verify_package(_signed_zip(manifest=manifest))

    by_slot = {row.slot: row for row in verified.manifest.slots}
    assert set(by_slot) == {"composer.dock", "settings.section"}
    assert by_slot["composer.dock"].layout == {"kind": "readout", "route": "/dock"}
    assert by_slot["settings.section"].layout == {"kind": "settings"}
    assert verified.manifest.as_dict()["slots"][0]["id"] == "quota_dock"


@pytest.mark.parametrize("overrides, code", [
    ({"id": "Bad id"}, "invalid_manifest"),
    ({"slot": "window.chrome"}, "invalid_manifest"),
    ({"layout": {"kind": "react"}}, "invalid_manifest"),
    ({"layout": {"kind": "readout", "route": "https://evil.example"}}, "invalid_manifest"),
    ({"layout": {"kind": "readout", "route": "../escape"}}, "invalid_manifest"),
    ({"layout": {"kind": "readout", "route": "/dock?x=1"}}, "invalid_manifest"),
    ({"permissions": ["unknown"]}, "invalid_manifest"),
])
def test_slots_reject_malformed_declarations(overrides, code):
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {"slots": [_slot(**overrides)]},
    })
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=manifest))
    assert caught.value.code == code


def test_slots_require_ui_pages_permission():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["log"],
        "contributes": {"slots": [_slot()]},
    })
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=manifest))
    assert "ui:pages" in str(caught.value)


def test_a_settings_section_slot_requires_the_plugin_to_declare_settings():
    manifest = _manifest({
        "schema": 2,
        "permissions": ["ui:pages"],
        "contributes": {"slots": [_slot(
            id="quota_options", slot="settings.section",
            title="额度选项", layout={"kind": "settings"},
        )]},
    })
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest=manifest))
    assert caught.value.code == "invalid_manifest"
