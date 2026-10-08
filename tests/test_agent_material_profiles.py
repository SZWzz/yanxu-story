"""AW10: model-visible preset profiles are proposal-only until author adoption."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tools import build_story_tool_registry
from backend.story_material_candidates import apply_selection, preview_candidate, stage
from backend.story_material_field_service import MaterialFieldService
from backend.story_material_type_service import MaterialTypeService
from backend.story_record_markdown import sync_story_record
from backend.story_state import StoryStateError
from material_fixtures import material_notes, material_store


def _context(store, tmp_path):
    return AgentToolContext(
        project_id=store.project_id,
        session_id="aw10-session",
        turn_id="aw10-turn",
        run_id="aw10-run",
        attempt_id="aw10-attempt",
        store=store,
        notes_root=material_notes(tmp_path),
        context_snapshot={"context_version": 2, "scope": "author", "work_scope": "project"},
        tool_call_id="aw10-call",
    )


def _invoke(registry, name, context, **values):
    definition = registry.get(name)
    return asyncio.run(definition.handler(context, definition.args_model(**values)))


def test_profile_candidate_is_pending_then_atomically_updates_real_profile_and_summary(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, store, "entity", entity)
    entity = store.get_entity(entity["id"])
    before = store.get_character_profile(entity["id"])

    proposal = stage(
        store,
        entity["id"],
        entity["revision_id"],
        {
            "summary": "候选简介",
            "profile": {"builtin:appearance": "银灰色长发"},
        },
        reason="补充人物档案",
    )

    # Staging never writes either owner.
    assert store.get_entity(entity["id"]) == entity
    assert store.get_character_profile(entity["id"]) == before
    preview = preview_candidate(store, proposal["id"], notes_root=notes)
    assert {field["path"] for field in preview["fields"]} == {"summary", "builtin:appearance"}
    assert next(field for field in preview["fields"] if field["path"] == "builtin:appearance")["before"] is None

    adopted = apply_selection(
        store,
        proposal["id"],
        ["summary", "builtin:appearance"],
        preview["entity_revision"],
        preview["preview_hash"],
        "aw10-apply-profile-summary",
        notes_root=notes,
    )

    assert store.get_entity(entity["id"])["summary"] == "候选简介"
    assert store.get_character_profile(entity["id"])["profile"]["appearance"] == "银灰色长发"
    assert adopted["applied_paths"] == ["builtin:appearance", "summary"]
    assert adopted["story_commit_id"]
    source_path = (store.get_entity(entity["id"])["metadata"].get("story_rule_source") or {}).get("document_path")
    assert source_path
    document = (notes / source_path).read_text(encoding="utf-8")
    assert "银灰色长发" in document and "候选简介" in document


@pytest.mark.parametrize(
    ("kind", "path", "value", "getter", "stored_field"),
    [
        ("character", "builtin:personality", "冷静克制", "get_character_profile", "personality"),
        ("place", "builtin:environment", "常年有雾", "get_place_profile", "environment"),
        ("location", "builtin:access_limits", "日落后封闭", "get_place_profile", "access_limits"),
        ("organization", "builtin:purpose", "守护旧城", "get_organization_profile", "purpose"),
        ("faction", "builtin:goals", "夺取航道", "get_faction_profile", "goals"),
        ("world", "builtin:society", "由港口城邦组成", "get_world_profile", "society"),
        ("world_rule", "builtin:conditions", "月相盈满时生效", "get_world_rule_profile", "conditions"),
        ("object", "builtin:function", "记录持有者的梦", "get_object_profile", "function"),
        ("item", "builtin:limits_cost", "每次使用失去记忆", "get_object_profile", "limits_cost"),
        ("term", "builtin:aliases", ["雾港", "北岸旧城"], "get_term_profile", "aliases"),
    ],
)
def test_builtin_profiles_route_to_the_existing_typed_profile_owner(
    tmp_path, kind, path, value, getter, stored_field
):
    store = material_store(tmp_path)
    entity = store.create_entity(kind=kind, name=f"条目-{kind}", summary="旧简介")
    proposal = stage(
        store,
        entity["id"],
        entity["revision_id"],
        {"profile": {path: value}},
        reason="完善预设档案",
    )
    preview = preview_candidate(store, proposal["id"])
    assert preview["available_paths"] == [path]
    assert preview["fields"][0]["after"] == value

    apply_selection(
        store,
        proposal["id"],
        [path],
        preview["entity_revision"],
        preview["preview_hash"],
        f"apply-{kind}",
    )

    assert getattr(store, getter)(entity["id"])["profile"][stored_field] == value


def test_invalid_profile_value_rejects_the_whole_selected_batch(tmp_path):
    store = material_store(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    proposal = store.create_proposal(
        kind="material_update",
        payload={
            "entity_id": entity["id"],
            "changes": {"summary": "不应部分落地", "profile": {"builtin:appearance": 42}},
            "expected_revision_id": entity["revision_id"],
        },
        source_revision=entity["revision_id"],
        before={"kind": "character"},
    )

    with pytest.raises(StoryStateError, match="must be text"):
        apply_selection(store, proposal["id"], ["summary", "builtin:appearance"])

    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert store.get_character_profile(entity["id"])["profile"] == {}
    assert store.list_commits() == []


def test_material_profile_tools_are_eligibility_gated_and_never_return_extensions(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="人物简介")
    store.update_character_profile(
        entity["id"], {"appearance": "公开外貌", "personality": "克制"},
        expected_revision_id=entity["revision_id"],
    )
    fields = MaterialFieldService(store, notes)
    extension = fields.create_field("builtin:character", "灵根", "text")
    values = fields.read_values(entity["id"])
    fields.write_values(entity["id"], {extension["id"]: "绝密扩展值"}, values["revision_id"])

    registry = build_story_tool_registry()
    context = _context(store, tmp_path)
    schema = _invoke(registry, "get_material_schema", context, entity_id=entity["id"])
    detail = _invoke(registry, "get_material_detail", context, entity_id=entity["id"])

    serialized = json.dumps({"schema": schema, "detail": detail}, ensure_ascii=False)
    assert "builtin:appearance" in serialized
    assert "公开外貌" in serialized
    assert "绝密扩展值" not in serialized
    assert extension["id"] not in serialized
    assert "绝密扩展值" not in json.dumps(schema, ensure_ascii=False)
    appearance = next(field for field in schema["fields"] if field["id"] == "builtin:appearance")
    assert appearance["read_only"] is False
    assert appearance["proposal_allowed"] is True

    staged = _invoke(
        registry,
        "stage_material_change",
        context,
        entity_id=entity["id"],
        source_revision=store.get_entity(entity["id"])["revision_id"],
        changes={"profile": {"builtin:appearance": "候选外貌"}},
        reason="候选",
    )
    assert "候选外貌" not in json.dumps(staged, ensure_ascii=False)
    assert store.get_character_profile(entity["id"])["profile"]["appearance"] == "公开外貌"

    private_type = MaterialTypeService(store, notes).create_type("私有角色", base_kind="character")
    private_entity_id = MaterialTypeService(store, notes).create_material(
        private_type["id"], "私有角色名", "私有简介"
    )["id"]
    for tool_name in ("get_material_schema", "get_material_detail"):
        with pytest.raises(StoryStateError):
            _invoke(registry, tool_name, context, entity_id=private_entity_id)


def test_external_story_document_edit_after_preview_is_not_overwritten(tmp_path):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, store, "entity", entity)
    entity = store.get_entity(entity["id"])
    proposal = stage(
        store,
        entity["id"],
        entity["revision_id"],
        {"summary": "候选简介", "profile": {"builtin:appearance": "候选外貌"}},
        reason="资料候选",
    )
    preview = preview_candidate(store, proposal["id"], notes_root=notes)
    source_path = entity["metadata"]["story_rule_source"]["document_path"]
    document = notes / source_path
    original = document.read_text(encoding="utf-8")
    document.write_text(original + "\n作者新加的说明。\n", encoding="utf-8")

    with pytest.raises(StoryStateError, match="preview_stale|source|changed"):
        apply_selection(
            store,
            proposal["id"],
            ["summary", "builtin:appearance"],
            preview["entity_revision"],
            preview["preview_hash"],
            "aw10-stale-source",
            notes_root=notes,
        )

    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert store.get_character_profile(entity["id"])["profile"] == {}
    assert "作者新加的说明" in document.read_text(encoding="utf-8")
    assert store.get_proposal(proposal["id"])["status"] == "pending"


def test_profile_document_and_database_roll_back_together_on_finalize_failure(tmp_path, monkeypatch):
    store = material_store(tmp_path)
    notes = material_notes(tmp_path)
    entity = store.create_entity(kind="character", name="林默", summary="旧简介")
    sync_story_record(notes, store, "entity", entity)
    entity = store.get_entity(entity["id"])
    proposal = stage(
        store,
        entity["id"],
        entity["revision_id"],
        {"summary": "候选简介", "profile": {"builtin:appearance": "候选外貌"}},
        reason="资料候选",
    )
    preview = preview_candidate(store, proposal["id"], notes_root=notes)
    source_path = entity["metadata"]["story_rule_source"]["document_path"]
    document = notes / source_path
    original = document.read_text(encoding="utf-8")

    def fail_profile(entity_id, profile, *, expected_revision_id):
        raise StoryStateError("simulated typed profile write failure")

    monkeypatch.setattr(store, "update_character_profile", fail_profile)
    with pytest.raises(StoryStateError, match="simulated typed profile write failure"):
        apply_selection(
            store,
            proposal["id"],
            ["summary", "builtin:appearance"],
            preview["entity_revision"],
            preview["preview_hash"],
            "aw10-rollback",
            notes_root=notes,
        )

    assert store.get_entity(entity["id"])["summary"] == "旧简介"
    assert store.get_character_profile(entity["id"])["profile"] == {}
    assert document.read_text(encoding="utf-8") == original
    assert store.get_proposal(proposal["id"])["status"] == "pending"


def test_candidate_staging_is_not_a_second_canon_approval_or_autocommit_path():
    definition = build_story_tool_registry().get("stage_material_change")
    assert definition.access == "propose"
    assert definition.requires_approval is False
    assert definition.auto_commit_on_approval is False
