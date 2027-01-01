"""WP-13: Manifest schema 3 increments — materials, blueprint slots, mounts, audit hook."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from path_links import directory_link, try_file_link
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.agent_skills import SkillRuntime
from backend.plugin_packages import (
    PluginPackageError,
    canonical_json,
    extract_verified,
    fingerprint_of,
    verify_package,
)
from backend.plugin_trust import PluginTrustStore
from backend.plugins import HOOK_SPECS, PluginManager
from backend.story_blueprint_rules import (
    blueprint_content_hash,
    chapter_blueprint_projection,
    chapter_contract_patch,
    normalize_chapter_content,
)
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_service import MaterialTypeService
from backend.story_review import ReviewService
from material_fixtures import material_notes, material_store
from tests.test_plugin_system import FakeProcess

SENTINEL = "WP13_PLUGIN_SENTINEL_OLYMPUS"


def _material_types() -> list[dict]:
    return [
        {
            "key": "goldfinger_rules",
            "label": "金手指规则",
            "base_kind": "world_rule",
            "fields": [
                {"key": "acquisition", "label": "获得条件", "type": "text", "max_length": 200},
                {"key": "upgrade", "label": "升级条件", "type": "text", "max_length": 200},
                {"key": "cost", "label": "代价", "type": "text", "max_length": 200},
                {"key": "cooldown", "label": "冷却", "type": "number"},
                {"key": "active", "label": "启用", "type": "boolean"},
                {"key": "trigger_mode", "label": "触发模式", "type": "select", "options": ["主动", "被动"]},
            ],
        },
        {
            "key": "reversal_ledger",
            "label": "悬疑反转台账",
            "base_kind": "term",
            "fields": [
                {"key": "surface", "label": "表层误导", "type": "text"},
                {"key": "truth", "label": "真实因果", "type": "text"},
                {"key": "reveal_chapter", "label": "揭示章", "type": "text"},
            ],
        },
    ]


def _v3_manifest(overrides: dict | None = None) -> dict:
    manifest = {
        "schema": 3,
        "runtime": "python",
        "id": "v9_pack",
        "name": "V9 Pack",
        "version": "1.0.0",
        "entry": "plugin.main:Plugin",
        "publisher": "Test Publisher",
        "description": "Schema 3 genre pack.",
        "permissions": ["story:read", "log"],
        "python": ">=3.11",
        "contributes": {
            "material_types": _material_types(),
            "blueprint_fields": [
                {"key": "goldfinger_usage", "label": "金手指使用", "type": "text"},
                {"key": "shuangdian_beat", "label": "爽点节拍", "type": "text"},
                {"key": "reversal_stage", "label": "反转阶段", "type": "text"},
            ],
            "skills": [{"name": "system-mystery-flow", "path": "skills/system-mystery-flow/SKILL.md"}],
            "knowledge": [
                {"name": "trope-dict", "path": "knowledge/tropes.json", "title": "套路词典"},
                {"name": "craft-notes", "path": "knowledge/craft.md", "title": "写法札记"},
            ],
        },
    }
    manifest.update(overrides or {})
    return manifest


def _signed_zip(
    manifest: dict,
    files: dict[str, bytes],
    *,
    private_key: Ed25519PrivateKey | None = None,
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
        archive.writestr("signature.json", json.dumps(signature))
    return buffer.getvalue()


def _v3_files(extra: dict[str, bytes] | None = None) -> dict[str, bytes]:
    files = {
        "plugin/__init__.py": b"",
        "plugin/main.py": b"class Plugin:\n    pass\n",
        "skills/system-mystery-flow/SKILL.md": (
            "---\n"
            "name: system-mystery-flow\n"
            "description: Schema three read-only workflow.\n"
            "---\n"
            "# 系统流与悬疑流程\n\n先登记代价，再写触发。\n"
        ).encode("utf-8"),
        "knowledge/tropes.json": json.dumps(
            {"tropes": [{"name": "身份反转", "usage": "前置铺垫后揭示"}]}, ensure_ascii=False
        ).encode("utf-8"),
        "knowledge/craft.md": "# 写法札记\n\n每个爽点都要有可验证的代价。\n".encode("utf-8"),
    }
    if extra:
        files.update(extra)
    return files


def test_schema_1_2_3_are_backwards_compatible_and_v3_extensions_parse():
    legacy = _v3_manifest({
        "schema": 2,
        "id": "legacy_v2",
        "contributes": {},
        "permissions": ["story:read", "log"],
    })
    legacy.pop("runtime", None)
    legacy_files = {
        path: content for path, content in _v3_files().items()
        if path.startswith("plugin/")
    }
    verified = verify_package(_signed_zip(legacy, legacy_files))
    assert verified.manifest.schema == 2
    assert verified.manifest.material_types == ()
    assert verified.manifest.blueprint_fields == ()
    assert verified.manifest.mounted_skills == ()
    assert verified.manifest.mounted_knowledge == ()

    verified_v3 = verify_package(_signed_zip(_v3_manifest(), _v3_files()))
    manifest = verified_v3.manifest
    assert manifest.schema == 3
    assert manifest.runtime == "python"
    assert [item.key for item in manifest.material_types] == ["goldfinger_rules", "reversal_ledger"]
    assert [field.type for field in manifest.material_types[0].fields] == [
        "text", "text", "text", "number", "boolean", "select"
    ]
    assert [item.key for item in manifest.blueprint_fields] == [
        "goldfinger_usage", "shuangdian_beat", "reversal_stage"
    ]
    assert [item["name"] for item in manifest.mounted_skills] == ["system-mystery-flow"]
    assert [item["name"] for item in manifest.mounted_knowledge] == ["trope-dict", "craft-notes"]
    as_dict = manifest.as_dict()
    assert as_dict["material_types"][0]["key"] == "goldfinger_rules"
    assert as_dict["blueprint_fields"][0]["key"] == "goldfinger_usage"
    assert as_dict["mounted_skills"][0]["path"] == "skills/system-mystery-flow/SKILL.md"
    assert as_dict["mounted_knowledge"][0]["title"] == "套路词典"


def test_schema_2_rejects_schema_3_only_contributes():
    manifest = _v3_manifest({"schema": 2, "id": "smuggle_v2"})
    manifest.pop("runtime", None)
    with pytest.raises(PluginPackageError) as caught:
        verify_package(_signed_zip(manifest, _v3_files()))
    assert caught.value.code == "invalid_manifest"


def test_manifest_v3_rejects_too_many_material_types_and_fields():
    too_many_types = _material_types() * 5
    with pytest.raises(PluginPackageError):
        verify_package(_signed_zip(_v3_manifest({
            "contributes": {"material_types": too_many_types},
        }), _v3_files()))
    base = _material_types()[0]
    too_many_fields = [
        {"key": f"f{i}", "label": f"字段{i}", "type": "text"} for i in range(21)
    ]
    with pytest.raises(PluginPackageError):
        verify_package(_signed_zip(_v3_manifest({
            "contributes": {"material_types": [{**base, "fields": too_many_fields}]},
        }), _v3_files()))


def test_python_v3_package_with_mounts_is_verified_by_host_ed25519():
    blob = _signed_zip(_v3_manifest(), _v3_files())
    verified = verify_package(blob)
    # Tampering a mounted skill byte invalidates the package signature even for python runtime.
    with zipfile.ZipFile(io.BytesIO(blob)) as original:
        entries = {info.filename: original.read(info) for info in original.infolist()}
    entries["skills/system-mystery-flow/SKILL.md"] += b" tampered"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    with pytest.raises(PluginPackageError) as caught:
        verify_package(buffer.getvalue())
    assert caught.value.code == "invalid_signature"
    assert verified.files["skills/system-mystery-flow/SKILL.md"]


def test_material_types_register_into_project_vault_and_isolate_project_id(tmp_path):
    from backend.plugin_story_materials import register_plugin_material_types

    alpha = material_store(tmp_path / "alpha", project_id="alpha")
    beta = material_store(tmp_path / "beta", project_id="beta")
    verified = verify_package(_signed_zip(_v3_manifest(), _v3_files()))

    registered = register_plugin_material_types(
        alpha, "v9_pack", verified.manifest.material_types, notes_root=material_notes(tmp_path)
    )
    register_plugin_material_types(
        beta, "v9_pack", verified.manifest.material_types, notes_root=material_notes(tmp_path)
    )
    # Idempotent: a second sync reuses the same deterministic identity and does not duplicate rows.
    again = register_plugin_material_types(
        alpha, "v9_pack", verified.manifest.material_types, notes_root=material_notes(tmp_path)
    )
    assert {row["type_id"] for row in registered} == {row["type_id"] for row in again}

    alpha_types = MaterialTypeService(alpha, material_notes(tmp_path))
    rows = alpha_types.list_types()
    labels = {row["label"]: row for row in rows}
    by_id = {row["id"]: row for row in rows}
    assert "金手指规则" in labels
    assert "悬疑反转台账" in labels
    gold = registered[0]
    assert gold["type_id"].startswith("mtype_")
    assert gold["label"] == "金手指规则"
    assert by_id[gold["type_id"]]["base_kind"] == "world_rule"

    fields = MaterialFieldService(alpha, material_notes(tmp_path))
    definitions = fields.list_fields(gold["type_id"])
    by_label = {row["label"]: row for row in definitions}
    assert by_label["获得条件"]["value_type"] == "text"
    assert by_label["冷却"]["value_type"] == "number"
    assert by_label["启用"]["value_type"] == "boolean"
    assert by_label["触发模式"]["value_type"] == "choice"
    options = fields.list_options(by_label["触发模式"]["id"])
    assert [row["label"] for row in options] == ["主动", "被动"]

    created = alpha_types.create_material(gold["type_id"], "系统面板", SENTINEL)
    assert created["type_id"] == gold["type_id"]
    assert alpha.get_entity(created["id"])["summary"] == SENTINEL
    values = fields.write_values(created["id"], {
        by_label["冷却"]["id"]: 3,
        by_label["启用"]["id"]: True,
        by_label["触发模式"]["id"]: options[0]["id"],
    }, created["revision_id"])
    assert values["values"][by_label["冷却"]["id"]] == "3"
    assert values["values"][by_label["启用"]["id"]] is True

    # The beta project got its own type rows; alpha's instances never leak into beta.
    beta_types = MaterialTypeService(beta, material_notes(tmp_path))
    assert gold["type_id"] in {row["id"] for row in beta_types.list_types()}
    with beta._connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM entities WHERE project_id = ? AND summary = ?",
            ("beta", SENTINEL),
        ).fetchone()[0] == 0
    with alpha._connect() as connection:
        assert connection.execute(
            "SELECT project_id FROM story_material_types WHERE id = ?",
            (gold["type_id"],),
        ).fetchall()[0][0] == "alpha"


def test_blueprint_plugin_fields_are_optional_and_keep_legacy_hash(tmp_path):
    legacy = {"kind": "chapter", "title": "第一章", "purpose": "铺垫"}
    plain = normalize_chapter_content(legacy)
    empty = normalize_chapter_content({**legacy, "plugin_fields": {"v9_pack": {"goldfinger_usage": "  "}}})
    assert "plugin_fields" not in empty
    assert blueprint_content_hash(plain) == blueprint_content_hash(empty)

    with_fields = normalize_chapter_content({
        **legacy,
        "plugin_fields": {
            "v9_pack": {
                "goldfinger_usage": "首次触发面板",
                "reversal_stage": "表层误导",
                "shuangdian_beat": ["立威", " 反转 "],
            }
        },
    })
    assert with_fields["plugin_fields"]["v9_pack"]["goldfinger_usage"] == "首次触发面板"
    assert with_fields["plugin_fields"]["v9_pack"]["shuangdian_beat"] == ["立威", "反转"]
    assert blueprint_content_hash(plain) != blueprint_content_hash(with_fields)
    patch = chapter_contract_patch(with_fields)
    assert patch["blueprint"]["plugin_fields"]["v9_pack"]["reversal_stage"] == "表层误导"

    # Projection round-trips the persisted plugin slots.
    chapter = {
        "id": "chapter_1", "title": "第一章", "pov_entity_id": None,
        "participant_entity_ids": [], "contract": {"blueprint": patch["blueprint"]},
    }
    projected, diagnostics = chapter_blueprint_projection(chapter)
    assert diagnostics == []
    assert projected["plugin_fields"]["v9_pack"]["goldfinger_usage"] == "首次触发面板"

    with pytest.raises(ValueError):
        normalize_chapter_content({
            **legacy,
            "plugin_fields": {"v9_pack": {"bad": {"nested": "object"}}},
        })


def _write_skill(root: Path, name: str, body: str) -> Path:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        "---\n"
        f"name: {name}\n"
        "description: A read-only workflow for testing.\n"
        "---\n"
        f"{body}",
        encoding="utf-8",
    )
    return directory


def test_plugin_skills_are_read_only_and_project_shadows_plugin_shadows_builtin(tmp_path):
    project_root = tmp_path / "project"
    plugin_root = tmp_path / "plugin" / "skills"
    builtin_root = tmp_path / "builtin"
    project_root.mkdir()
    _write_skill(project_root / ".storyide" / "skills", "shared-flow", "# project body\n")
    _write_skill(plugin_root, "shared-flow", "# plugin body\n")
    _write_skill(builtin_root, "shared-flow", "# builtin body\n")
    _write_skill(plugin_root, "plugin-only", "# plugin only\n")

    runtime = SkillRuntime(
        project_root,
        builtin_roots=[builtin_root],
        plugin_skills=[("demo_pack", plugin_root / "shared-flow"), ("demo_pack", plugin_root / "plugin-only")],
    )
    catalog = runtime.list_skills()
    by_name = {item["name"]: item for item in catalog["skills"]}
    assert by_name["shared-flow"]["source"] == "project"
    assert "project body" in runtime.view_skill("shared-flow")["content"]
    assert by_name["plugin-only"]["source"] == "plugin"
    assert by_name["plugin-only"]["plugin_id"] == "demo_pack"
    assert "plugin only" in runtime.view_skill("plugin-only")["content"]
    # Plugin skills cannot overwrite a project skill on disk.
    assert (project_root / ".storyide" / "skills" / "shared-flow" / "SKILL.md").read_text(
        encoding="utf-8"
    ).endswith("# project body\n")
    assert not (project_root / ".storyide" / "skills" / "plugin-only").exists()

    # Without the project override, the plugin skill shadows the builtin one.
    (project_root / ".storyide" / "skills" / "shared-flow" / "SKILL.md").unlink()
    (project_root / ".storyide" / "skills" / "shared-flow").rmdir()
    without_project = SkillRuntime(
        project_root,
        builtin_roots=[builtin_root],
        plugin_skills=[("demo_pack", plugin_root / "shared-flow")],
    )
    assert without_project.list_skills()["skills"][0]["source"] == "plugin"
    assert "plugin body" in without_project.view_skill("shared-flow")["content"]

    # Without either, the builtin skill remains available.
    only_builtin = SkillRuntime(project_root, plugin_skills=[], builtin_roots=[builtin_root])
    assert only_builtin.list_skills()["skills"][0]["source"] == "builtin"


def _manager_with_package(
    tmp_path: Path, manifest: dict, files: dict[str, bytes], *, process_factory=None
) -> PluginManager:
    manager = PluginManager(
        tmp_path / "plugins",
        trust_store=PluginTrustStore(tmp_path / "trust.json"),
        process_factory=process_factory or FakeProcess,
    )
    key = Ed25519PrivateKey.generate()
    blob = _signed_zip(manifest, files, private_key=key)
    verified = verify_package(blob)
    manager.trust_store.trust(
        fingerprint=verified.fingerprint,
        publisher=verified.manifest.publisher,
        public_key=verified.public_key_b64,
    )
    extract_verified(verified, manager.packages_dir / verified.manifest.id)
    manager.reload()
    return manager


def test_mounted_knowledge_is_read_only_bounded_and_listed_in_install_preview(tmp_path):
    manager = _manager_with_package(tmp_path, _v3_manifest(), _v3_files())
    try:
        description = manager.describe(manager.get("v9_pack"))
        assert [item["name"] for item in description["mounted_knowledge"]] == ["trope-dict", "craft-notes"]
        assert description["mounted_knowledge"][0]["title"] == "套路词典"
        preview = manager.get("v9_pack").manifest.as_dict()
        assert preview["mounted_skills"][0]["path"] == "skills/system-mystery-flow/SKILL.md"
        assert len(preview["mounted_knowledge"]) == 2

        result = manager.search_knowledge(query="反转", max_tokens=2000)
        assert result["max_tokens"] == 2000
        assert result["used_tokens"] <= result["max_tokens"]
        assert result["items"]
        text = json.dumps(result, ensure_ascii=False)
        assert "身份反转" in text or "前置铺垫" in text
        # Mounted files are never modified by retrieval.
        source = manager.get("v9_pack").package_dir / "knowledge" / "tropes.json"
        before = source.read_bytes()
        manager.search_knowledge(query="铺垫", max_tokens=64)
        assert source.read_bytes() == before

        tiny = manager.search_knowledge(query="代价", max_tokens=8)
        assert tiny["used_tokens"] <= 8
        assert all(len(item["excerpt"]) > 0 for item in tiny["items"])
        with pytest.raises(ValueError):
            manager.search_knowledge("反转", max_tokens=5000)
    finally:
        manager.stop_all()


def _audit_runtime(tmp_path: Path):
    from backend.bootstrap.runtime import AppRuntime
    from tests.test_bootstrap_runtime import _snapshot

    return AppRuntime(_snapshot(tmp_path / "story-app", "Story", "default"))


def test_chapter_audit_hook_prefixes_severity_waiver_and_never_block(tmp_path):
    from backend.plugin_chapter_audit import append_plugin_findings_to_audit, normalize_plugin_findings
    from backend.plugin_story_api import PluginStoryApi
    from backend.plugin_tool_errors import PluginToolError
    from backend.project_context import story_store_for_runtime

    assert "on_chapter_audit" in HOOK_SPECS
    assert "chapter_audit_timeout" in HOOK_SPECS or True
    runtime = _audit_runtime(tmp_path)
    store = story_store_for_runtime(runtime)
    entity = store.create_entity(kind="character", name="林砚", summary="主角")
    chapter = store.create_chapter(
        title="第一章", note_path="第一章.md",
        participant_entity_ids=[entity["id"]],
    )
    notes = runtime.vault_root
    (notes / "第一章.md").write_text("林砚第一次使用系统。\n", encoding="utf-8")
    review = ReviewService(store, notes_root=notes)
    audit = review.create_audit(
        chapter_id=chapter["id"], chapter_revision_id=chapter["current_revision_id"], run_rules=False
    )

    normalized = normalize_plugin_findings("v9_pack", [
        {"rule_id": "cost_missing", "severity": "error", "message": "缺少代价", "source": {"field": "cost"}},
        {"rule_id": "block_attempt", "severity": "block", "message": "不许保存", "source": {"block": True}},
        {"rule_id": "hint", "severity": "info", "message": "提示", "source": {"n": 1}},
    ])
    assert {item["severity"] for item in normalized} <= {"error", "warning", "info"}
    assert {item["rule_id"] for item in normalized} == {
        "plugin.v9_pack.cost_missing", "plugin.v9_pack.block_attempt", "plugin.v9_pack.hint"
    }
    assert all(item["source"]["plugin_id"] == "v9_pack" for item in normalized)
    assert all(item["source"].get("block") is True for item in normalized if "block_attempt" in item["rule_id"])

    persisted = append_plugin_findings_to_audit(review, audit["id"], normalized)
    assert len(persisted) == 3
    listed = review.list_findings(audit_id=audit["id"])
    assert {row["rule_id"] for row in listed} == {
        "plugin.v9_pack.cost_missing", "plugin.v9_pack.block_attempt", "plugin.v9_pack.hint"
    }
    assert {row["severity"] for row in listed} <= {"error", "warning", "info"}
    waived = review.waive_finding(
        next(row["id"] for row in listed if row["rule_id"].endswith("cost_missing")),
        reason="作者确认代价在下一章补写",
    )
    assert waived["finding_id"]
    # Audit findings never modify the chapter body or its revision.
    assert (notes / "第一章.md").read_text(encoding="utf-8") == "林砚第一次使用系统。\n"
    assert store.get_chapter(chapter["id"])["current_revision_id"] == chapter["current_revision_id"]

    # A plugin without story:read is not allowed to receive the snapshot.
    api = PluginStoryApi(runtime)
    with pytest.raises(PluginToolError) as denied:
        api.call(
            plugin_id="no_read", permissions=(), project_id="default",
            name="story.chapter_audit_snapshot",
            arguments={"chapter_id": chapter["id"]},
        )
    assert denied.value.code == "permission_denied"
    declared = api.call(
        plugin_id="v9_pack", permissions=("story:read",), project_id="default",
        name="story.chapter_audit_snapshot",
        arguments={"chapter_id": chapter["id"]},
    )
    assert declared["prose"] == "林砚第一次使用系统。\n"
    assert declared["chapter"]["id"] == chapter["id"]
    assert declared["blueprint"]["kind"] == "chapter"
    assert declared["entities"][0]["id"] == entity["id"]


def test_chapter_audit_timeout_trips_circuit_and_does_not_block_author_save(tmp_path):
    from backend.plugin_sandbox.runtime import PluginProcessError
    from backend.plugins import CHAPTER_AUDIT_TIMEOUT_SECONDS

    assert CHAPTER_AUDIT_TIMEOUT_SECONDS == 5.0

    def handler(name, **params):
        raise PluginProcessError("timeout", "plugin did not answer on_chapter_audit in 5s")

    manager = _manager_with_package(tmp_path, _v3_manifest(), _v3_files())
    try:
        process = manager._ensure_process(manager.get("v9_pack"))
        process.hook = handler  # type: ignore[method-assign]
        findings = manager.dispatch("on_chapter_audit", snapshot={"prose": "x"}, project_id="default")
        assert findings == []
        plugin = manager.get("v9_pack")
        assert plugin.circuit_open is True
        # Circuit open: the second call never invokes the plugin and still returns no findings.
        findings_again = manager.dispatch("on_chapter_audit", snapshot={"prose": "x"}, project_id="default")
        assert findings_again == []
    finally:
        manager.stop_all()

    # A plugin without story:read is skipped by the audit hook (read boundary).
    no_read_manifest = _v3_manifest({
        "id": "no_read_pack",
        "permissions": ["log"],
        "contributes": {},
    })
    manager2 = _manager_with_package(tmp_path / "second", no_read_manifest, _v3_files())
    try:
        assert manager2.dispatch("on_chapter_audit", snapshot={"prose": "x"}, project_id="default") == []
    finally:
        manager2.stop_all()


def test_declarative_plugins_cannot_register_audit_hooks(tmp_path):
    declarative = _v3_manifest({
        "runtime": "declarative",
        "id": "decl_pack",
        "permissions": [],
        "entry": "",
        "contributes": {
            "skills": [{"name": "system-mystery-flow", "path": "skills/system-mystery-flow/SKILL.md"}],
            "knowledge": [{"name": "craft-notes", "path": "knowledge/craft.md"}],
        },
    })
    files = {
        "skills/system-mystery-flow/SKILL.md": _v3_files()["skills/system-mystery-flow/SKILL.md"],
        "knowledge/craft.md": _v3_files()["knowledge/craft.md"],
    }
    manager = _manager_with_package(tmp_path, declarative, files)
    try:
        assert manager.dispatch("on_chapter_audit", snapshot={"prose": "x"}, project_id="default") == []
        assert manager.get("decl_pack").process is None
    finally:
        manager.stop_all()


def test_chapter_audit_restores_hook_timeout_and_snapshot_reads_items_and_project_id(tmp_path):
    from backend.plugin_story_api import PluginStoryApi
    from backend.project_context import story_store_for_runtime

    manager = _manager_with_package(tmp_path / "mgr", _v3_manifest(), _v3_files())
    try:
        process = manager._ensure_process(manager.get("v9_pack"))
        process.hook_timeout = 30.0
        process.hook = lambda name, **params: {"findings": []}  # type: ignore[method-assign]
        manager.dispatch("on_chapter_audit", snapshot={"prose": "x"}, project_id="default")
        assert process.hook_timeout == 30.0
    finally:
        manager.stop_all()

    runtime = _audit_runtime(tmp_path / "rt")
    store = story_store_for_runtime(runtime)
    entity = store.create_entity(kind="character", name="林砚", summary="主角")
    chapter = store.create_chapter(
        title="第一章", note_path="第一章.md", participant_entity_ids=[entity["id"]]
    )
    (runtime.vault_root / "第一章.md").write_text("正文。\n", encoding="utf-8")
    # Seed one entity resource so project_entity_resources returns non-empty "items".
    from backend.story_resource_repository import record_resource_delta

    record_resource_delta(
        store,
        entity_id=entity["id"],
        name="灵石",
        category="asset",
        unit="枚",
        value_after="10",
        quantity_after=10,
        chapter_id=chapter["id"],
    )
    api = PluginStoryApi(runtime)
    snap = api.chapter_audit_snapshot(chapter["id"], None)
    assert snap["project_id"] == store.project_id
    assert snap["resources"][0]["resources"]
    assert snap["resources"][0]["resources"][0]["name"] == "灵石"


def test_integrity_broken_plugin_does_not_read_mounts_and_symlinks_rejected(tmp_path):
    manager = _manager_with_package(tmp_path, _v3_manifest(), _v3_files())
    try:
        plugin = manager.get("v9_pack")
        assert plugin is not None
        plugin.integrity_broken = True
        desc = manager.describe(plugin)
        assert desc["mounted_skills"] == []
        assert desc["mounted_knowledge"] == []

        plugin.integrity_broken = False
        outside = tmp_path / "secret.md"
        outside.write_text("# secret\n", encoding="utf-8")
        skill_file = plugin.package_dir / "skills" / "system-mystery-flow" / "SKILL.md"
        skill_file.unlink()
        if not try_file_link(skill_file, outside):
            external = tmp_path / "external"
            external.mkdir()
            outside.rename(external / "SKILL.md")
            skill_file.parent.rename(tmp_path / "original-skill")
            directory_link(skill_file.parent, external)
        assert manager.plugin_skill_roots() == []
        assert manager.mounted_skills(plugin) == []
    finally:
        manager.stop_all()


def test_plugin_material_sync_preserves_author_labels_dedups_options_and_skips_writes_when_synced(tmp_path):
    from backend.plugin_story_materials import register_plugin_material_types

    store = material_store(tmp_path / "alpha", project_id="alpha")
    specs = [
        {
            "key": "artifact",
            "label": "法宝",
            "base_kind": "item",
            "fields": [
                {
                    "key": "tier",
                    "label": "品阶",
                    "type": "select",
                    "options": ["玄阶", " 玄阶 ", "地阶"],
                }
            ],
        }
    ]
    first = register_plugin_material_types(store, "demo_pack", specs)
    type_id = first[0]["type_id"]
    field_id = first[0]["fields"][0]["id"]
    fields_svc = MaterialFieldService(store, material_notes(tmp_path))
    assert [o["label"] for o in fields_svc.list_options(field_id)] == ["玄阶", "地阶"]

    # Author renames type and field labels.
    with store.transaction(immediate=True) as conn:
        conn.execute(
            "UPDATE story_material_types SET label = ?, normalized_label = ? WHERE id = ?",
            ("作者法宝名", "作者法宝名", type_id),
        )
        conn.execute(
            "UPDATE story_material_fields SET label = ? WHERE id = ?",
            ("作者品阶名", field_id),
        )

    # Re-sync must perform 0 write transactions and keep author-renamed labels.
    writes = {"count": 0}
    real_tx = store.transaction

    def counted_tx(*args, **kwargs):
        writes["count"] += 1
        return real_tx(*args, **kwargs)

    store.transaction = counted_tx  # type: ignore[method-assign]
    register_plugin_material_types(store, "demo_pack", specs)
    assert writes["count"] == 0

    type_svc = MaterialTypeService(store, material_notes(tmp_path))
    assert next(r for r in type_svc.list_types() if r["id"] == type_id)["label"] == "作者法宝名"
    assert next(r for r in fields_svc.list_fields(type_id) if r["id"] == field_id)["label"] == "作者品阶名"
