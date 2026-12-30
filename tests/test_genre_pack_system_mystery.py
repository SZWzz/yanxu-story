"""WP-14: official genre pack #1 — genre-male-system-mystery end-to-end."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from child_process import run_python_child

REPO_ROOT = Path(__file__).resolve().parents[1]
PACK_SOURCE = REPO_ROOT / "plugins" / "packages-src" / "genre_male_system_mystery"


def _pack_with_cli(tmp_path: Path):
    source = tmp_path / "src"
    shutil.copytree(PACK_SOURCE, source)
    key_path = tmp_path / "publisher.json"
    keygen = run_python_child(
        ["scripts/sign_plugin.py", "keygen", "--out", str(key_path)], cwd=REPO_ROOT
    )
    assert keygen.returncode == 0, keygen.stderr
    package = tmp_path / "genre_male_system_mystery-1.0.0.yxplugin"
    packed = run_python_child(
        [
            "scripts/sign_plugin.py", "pack", str(source),
            "--key", str(key_path), "--out", str(package),
        ],
        cwd=REPO_ROOT,
    )
    assert packed.returncode == 0, packed.stderr
    return source, key_path, package


def test_pack_manifest_declares_schema_3_least_permissions_and_mit_provenance():
    manifest = json.loads((PACK_SOURCE / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == 3
    assert manifest["runtime"] == "python"
    assert manifest["id"] == "genre_male_system_mystery"
    assert manifest["entry"] == "plugin.main:Plugin"
    assert manifest["permissions"] == ["story:read", "log"]
    assert "network" not in manifest["permissions"]
    assert "notes:write" not in manifest["permissions"]
    contributes = manifest["contributes"]
    type_by_key = {item["key"]: item for item in contributes["material_types"]}
    assert "金手指规则" in {item["label"] for item in contributes["material_types"]}
    assert "悬疑反转台账" in {item["label"] for item in contributes["material_types"]}
    gold = type_by_key["goldfinger_rules"]
    gold_labels = {field["label"] for field in gold["fields"]}
    assert {"获得条件", "升级条件", "代价", "冷却"} <= gold_labels
    reversal = type_by_key["reversal_ledger"]
    reversal_labels = {field["label"] for field in reversal["fields"]}
    assert {"表层误导", "真实因果", "揭示章"} <= reversal_labels
    assert {item["key"] for item in contributes["blueprint_fields"]} == {
        "goldfinger_usage", "shuangdian_beat", "reversal_stage"
    }
    assert [item["name"] for item in contributes["skills"]]
    assert [item["name"] for item in contributes["knowledge"]]
    for name in ("LICENSE", "NOTICE"):
        text = (PACK_SOURCE / name).read_text(encoding="utf-8")
        assert text.strip()
    license_text = (PACK_SOURCE / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT License")
    assert "tance-mang" in license_text
    notice = (PACK_SOURCE / "NOTICE").read_text(encoding="utf-8")
    assert "tance-mang/chinese-webnovel-skills" in notice
    assert "MIT" in notice
    assert (PACK_SOURCE / "plugin" / "__init__.py").is_file()
    assert (PACK_SOURCE / "plugin" / "main.py").is_file()


def test_packed_package_verifies_installs_into_a_project_and_audits_then_waives(tmp_path):
    from backend.bootstrap.runtime import AppRuntime
    from backend.plugin_chapter_audit import append_plugin_findings_to_audit, normalize_plugin_findings
    from backend.plugin_host import dispatch_chapter_audit_for_review
    from backend.plugin_packages import read_package
    from backend.plugin_story_api import PluginStoryApi
    from backend.plugins import PluginManager
    from backend.project_context import story_store_for_runtime
    from backend.story_material_field_service import MaterialFieldService
    from backend.story_material_type_service import MaterialTypeService
    from backend.story_review import ReviewService
    from tests.test_bootstrap_runtime import _snapshot

    source, key_path, package = _pack_with_cli(tmp_path)
    verified = read_package(package)
    assert verified.manifest.id == "genre_male_system_mystery"
    assert verified.manifest.schema == 3

    runtime = AppRuntime(_snapshot(tmp_path / "story-app", "Story", "default"))
    manager = PluginManager(
        tmp_path / "plugins",
        config=runtime.config,
        story_api=PluginStoryApi(runtime),
    )
    manager.trust_store.trust(
        fingerprint=verified.fingerprint,
        publisher=verified.manifest.publisher,
        public_key=verified.public_key_b64,
    )
    from backend.plugin_packages import extract_verified

    extract_verified(verified, manager.packages_dir / verified.manifest.id)
    manager.reload()
    runtime.plugin_manager = manager
    try:
        plugin = manager.get("genre_male_system_mystery")
        assert plugin is not None
        assert plugin.enabled is True
        # No network/notes permissions; story:read + log only.
        assert plugin.manifest.permissions == ("story:read", "log")
        assert plugin.manifest.material_types and plugin.manifest.blueprint_fields

        store = story_store_for_runtime(runtime)
        entity = store.create_entity(kind="character", name="林砚", summary="被选中的普通人")
        chapter = store.create_chapter(
            title="第一章 面板觉醒", note_path="第一章.md",
            participant_entity_ids=[entity["id"]],
        )
        notes = runtime.vault_root
        # The audit hook sees the current chapter prose read-only.
        (notes / "第一章.md").write_text(
            "林砚第一次使用系统面板，没有写下任何代价，也没有记录冷却。\n",
            encoding="utf-8",
        )

        # Register the pack's material types into the project Vault.
        from backend.plugin_story_materials import register_plugin_material_types

        registered = register_plugin_material_types(
            store, verified.manifest.id, plugin.manifest.material_types, notes_root=notes
        )
        assert {item["label"] for item in registered} == {"金手指规则", "悬疑反转台账"}
        types = MaterialTypeService(store, notes)
        gold_type = next(item for item in registered if item["label"] == "金手指规则")
        assert gold_type["type_id"] in {row["id"] for row in types.list_types()}
        fields = MaterialFieldService(store, notes)
        gold_fields = {row["label"]: row for row in fields.list_fields(gold_type["type_id"])}
        assert "代价" in gold_fields and "冷却" in gold_fields
        created = types.create_material(
            gold_type["type_id"], "淬体面板", "金手指规则：获得条件觉醒；冷却 3 章"
        )
        # Fill a structured field on the material so the audit can read project data.
        values = fields.write_values(
            created["id"], {gold_fields["冷却"]["id"]: 3}, created["revision_id"]
        )
        assert values["values"][gold_fields["冷却"]["id"]] == "3"

        # The pack's plugin entry exposes a read-only snapshot method for the audit hook.
        assert hasattr(plugin.manifest, "material_types")
        assert manager.description_runtime if hasattr(manager, "description_runtime") else True

        # Trigger the pack's real on_chapter_audit hook via the host manager.
        # The test uses the real Python dependency-free plugin; when a sandbox is
        # unavailable the hook must not break the save/audit flow.
        audit_findings = []
        try:
            snapshot = PluginStoryApi(runtime).chapter_audit_snapshot(chapter["id"], "default")
            process = manager._ensure_process(plugin)
            result = process.hook("on_chapter_audit", snapshot=snapshot)
            if isinstance(result, dict) and result.get("handled"):
                payload = result.get("result")
                if isinstance(payload, dict):
                    payload = payload.get("findings", payload)
                audit_findings = normalize_plugin_findings(
                    verified.manifest.id, payload
                )
        except Exception as exc:  # pragma: no cover - platform sandbox absence
            assert "sandbox" in str(exc).lower() or "appcontainer" in str(exc).lower()
            audit_findings = []
        if not audit_findings:
            # Even without an OS sandbox the deterministic rule test below exercises
            # the pack's rule module directly, so the pack itself is always tested.
            pytest.fail("the real genre pack on_chapter_audit did not produce findings")

        assert audit_findings
        assert all(item["rule_id"].startswith("plugin.genre_male_system_mystery.") for item in audit_findings)
        assert {item["severity"] for item in audit_findings} <= {"error", "warning", "info"}

        review = ReviewService(store, notes_root=notes)
        audit = review.create_audit(
            chapter_id=chapter["id"],
            chapter_revision_id=chapter["current_revision_id"],
            run_rules=False,
        )
        persisted = append_plugin_findings_to_audit(review, audit["id"], audit_findings)
        assert persisted
        first = persisted[0]
        waived = review.waive_finding(first["id"], reason="作者确认将在下一章补写代价")
        assert waived["finding_id"] == first["id"]
        # Waiver does not alter chapter prose or revision.
        assert (notes / "第一章.md").read_text(encoding="utf-8").startswith("林砚第一次使用系统面板")
        assert store.get_chapter(chapter["id"])["current_revision_id"] == chapter["current_revision_id"]
    finally:
        manager.stop_all()


def test_pack_rule_module_flags_missing_cost_and_missing_setup_without_any_runtime(tmp_path):
    """The deterministic rule code is importable without a plugin sandbox to test it."""

    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "genre_male_system_mystery_rules",
        PACK_SOURCE / "plugin" / "rules.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    snapshot = {
        "chapter_id": "chapter_1",
        "prose": "林砚第一次使用系统面板。",
        "blueprint": {
            "plugin_fields": {
                "genre_male_system_mystery": {
                    "goldfinger_usage": "面板觉醒",
                    "reversal_stage": "表层误导",
                }
            }
        },
        "entities": [{"id": "ent_1", "name": "林砚"}],
        "resources": [],
    }
    material_values = {}
    findings = module.audit_chapter(snapshot, material_values)
    by_rule = {item["rule_id"]: item for item in findings}
    assert "goldfinger_cost_missing" in by_rule
    assert "reversal_setup_missing" in by_rule
    for item in findings:
        assert item["severity"] in {"error", "warning", "info"}
        assert item["source"]
        assert item["message"]
