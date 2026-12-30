"""WP-15: official genre pack #2 — genre-short-commercial (declarative, zero-permission)."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import json
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.plugin_packages import read_package, verify_package
from backend.plugins import PluginManager
from backend.plugin_story_api import PluginStoryApi
from backend.plugin_story_materials import register_plugin_material_types
from backend.plugin_trust import PluginTrustStore
from backend.agent_skills import SkillRuntime
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_service import MaterialTypeService
from child_process import run_python_child
from material_fixtures import material_notes, material_store

REPO_ROOT = Path(__file__).resolve().parents[1]
PACK_SOURCE = REPO_ROOT / "plugins" / "packages-src" / "genre_short_commercial"
SENTINEL = "WP15_SHORT_COMMERCIAL_SENTINEL"


def _load_sign_plugin():
    path = REPO_ROOT / "scripts" / "sign_plugin.py"
    spec = importlib.util.spec_from_file_location("sign_plugin_wp15", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_declarative_pack_manifest_lists_materials_blueprint_fields_and_mit_provenance():
    manifest = json.loads((PACK_SOURCE / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == 3
    assert manifest["runtime"] == "declarative"
    assert manifest["id"] == "genre_short_commercial"
    assert manifest["permissions"] == []
    assert "entry" not in manifest
    assert not (PACK_SOURCE / "plugin").exists()
    assert not (PACK_SOURCE / "wheels").exists()
    contributes = manifest["contributes"]
    labels = {item["label"] for item in contributes["material_types"]}
    assert "短篇选题与开局对比卡" in labels
    assert "发后数据复盘卡" in labels
    comparison = next(
        item for item in contributes["material_types"] if item["label"] == "短篇选题与开局对比卡"
    )
    assert {"标题候选", "导语钩子", "四维评分", "选定结局"} <= {
        field["label"] for field in comparison["fields"]
    }
    review = next(
        item for item in contributes["material_types"] if item["label"] == "发后数据复盘卡"
    )
    assert {"24h 观察", "72h 观察", "7d 观察", "完读与转化"} <= {
        field["label"] for field in review["fields"]
    }
    assert {item["key"] for item in contributes["blueprint_fields"]} == {
        "opening_variant_id", "paywall_hook", "emotion_target"
    }
    assert [item["name"] for item in contributes["skills"]]
    assert [item["name"] for item in contributes["knowledge"]]
    license_text = (PACK_SOURCE / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT License")
    assert "LanyXiaosheng" in license_text
    notice = (PACK_SOURCE / "NOTICE").read_text(encoding="utf-8")
    assert "LanyXiaosheng/bookflow-skill" in notice
    assert "MIT" in notice


def test_pack_installs_and_registers_materials_and_skills_on_simulated_windows_without_sandbox(
    tmp_path, monkeypatch
):
    # Simulate Windows where the plugin sandbox is unavailable: declarative packs
    # must still pack, verify, install, register materials, and load skills.
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr("backend.plugin_sandbox.confinement.sys.platform", "win32")

    # Pack with the signing CLI's in-process API under the simulated platform.
    sign_plugin = _load_sign_plugin()
    key_path = tmp_path / "publisher.json"
    sign_plugin.keygen(key_path)
    package = tmp_path / "genre_short_commercial-1.0.0.yxplugin"
    sign_plugin.pack(PACK_SOURCE, key_path, package)

    verified = read_package(package)
    assert verified.manifest.runtime == "declarative"
    assert verified.manifest.is_declarative is True
    assert verified.manifest.schema == 3
    assert "skills/short-commercial-flow/SKILL.md" in verified.files

    store = material_store(tmp_path / "vault", project_id="alpha")
    notes = material_notes(tmp_path)

    class MustNotStart:
        def __init__(self, **kwargs):
            raise AssertionError("declarative pack must never spawn a Python plugin process")

    manager = PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=MustNotStart,
        story_api=PluginStoryApi(
            SimpleNamespace(
                config={"story": {"project_id": "alpha"}},
                project_contexts=SimpleNamespace(
                    get=lambda *args, **kwargs: SimpleNamespace(story_store=store)
                ),
                vault_root=tmp_path,
            )
        ),
    )
    manager.trust_store.trust(
        fingerprint=verified.fingerprint,
        publisher=verified.manifest.publisher,
        public_key=verified.public_key_b64,
    )
    from backend.plugin_packages import extract_verified

    extract_verified(verified, manager.packages_dir / verified.manifest.id)
    manager.reload()
    manager.enable_plugin(verified.manifest.id)
    plugin = manager.get(verified.manifest.id)
    assert plugin is not None
    assert plugin.enabled is True
    assert plugin.process is None
    assert manager.describe(plugin)["status"] == "running"

    registered = register_plugin_material_types(
        store, verified.manifest.id, plugin.manifest.material_types, notes_root=notes
    )
    assert {item["label"] for item in registered} == {"短篇选题与开局对比卡", "发后数据复盘卡"}
    types = MaterialTypeService(store, notes)
    type_ids = {row["id"] for row in types.list_types()}
    for item in registered:
        assert item["type_id"] in type_ids
    comparison = next(item for item in registered if item["label"] == "短篇选题与开局对比卡")
    fields = MaterialFieldService(store, notes)
    comparison_fields = {row["label"]: row for row in fields.list_fields(comparison["type_id"])}
    assert "标题候选" in comparison_fields
    assert "导语钩子" in comparison_fields
    assert "四维评分" in comparison_fields
    assert "选定结局" in comparison_fields
    assert comparison_fields["四维评分"]["value_type"] == "number"
    assert comparison_fields["选定结局"]["value_type"] == "choice"
    created = types.create_material(comparison["type_id"], "选题A", SENTINEL)
    assert store.get_entity(created["id"])["summary"] == SENTINEL
    saved = fields.write_values(
        created["id"],
        {
            comparison_fields["标题候选"]["id"]: "重生后我在前夫婚礼上掀了桌",
            comparison_fields["四维评分"]["id"]: 8.5,
        },
        created["revision_id"],
    )
    assert saved["values"][comparison_fields["标题候选"]["id"]].startswith("重生后")
    assert saved["values"][comparison_fields["四维评分"]["id"]] == "8.5"

    # Read-only skills load through the host's SkillRuntime using the mounted root.
    roots = manager.plugin_skill_roots()
    assert any(plugin_id == "genre_short_commercial" for plugin_id, _ in roots)
    project_root = tmp_path / "project"
    project_root.mkdir()
    runtime = SkillRuntime(project_root, builtin_roots=[], plugin_skills=roots)
    catalog = runtime.list_skills()
    skill = next(item for item in catalog["skills"] if item["name"] == "short-commercial-flow")
    assert skill["source"] == "plugin"
    assert skill["plugin_id"] == "genre_short_commercial"
    viewed = runtime.view_skill("short-commercial-flow")
    assert "多开局" in viewed["content"]

    # Knowledge mounts are read-only and searchable with the token cap.
    found = manager.search_knowledge("钩子", max_tokens=2000)
    assert found["used_tokens"] <= 2000
    assert any(item["plugin_id"] == "genre_short_commercial" for item in found["items"])
    assert manager.search_knowledge("钩子", max_tokens=10)["used_tokens"] <= 10
    manager.stop_all()


def test_pack_declarative_manifest_rejects_any_permission_or_code(tmp_path):
    manifest = json.loads((PACK_SOURCE / "manifest.json").read_text(encoding="utf-8"))
    manifest["permissions"] = ["story:read"]
    with pytest.raises(Exception) as exc:
        verify_package(_signed_zip_manifest(manifest, PACK_SOURCE))
    assert "invalid_declarative_plugin" == getattr(exc.value, "code", None)


def _signed_zip_manifest(manifest: dict, source: Path) -> bytes:
    files = {}
    for path in sorted(source.rglob("*")):
        if path.is_file() and path.name not in {"manifest.json", "signature.json"}:
            files[path.relative_to(source).as_posix()] = path.read_bytes()
    return _signed_zip(manifest, files)


def _signed_zip(manifest: dict, files: dict[str, bytes]) -> bytes:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from backend.plugin_packages import canonical_json, fingerprint_of

    key = Ed25519PrivateKey.generate()
    public_b64 = base64.b64encode(
        key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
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
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        for path, content in files.items():
            archive.writestr(path, content)
        archive.writestr("signature.json", json.dumps(signature))
    return buffer.getvalue()
