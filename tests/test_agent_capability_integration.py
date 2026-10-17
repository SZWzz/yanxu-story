"""Contracts for the complete StoryIDE capability catalog exposed to Agent."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace

import pytest

from backend.agent_tool_outcomes import ToolDeferred
from backend.agent_tools import (
    AgentToolContext,
    _commit_approved_story_proposal,
    build_story_tool_registry,
)
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore


READ_TOOLS = {
    "ask_story_direction",
    "search_story_context",
    "preview_story_context",
    "analyze_chapter_semantics",
    "find_story_semantic_references",
    "get_story_entity",
    "get_story_relationship",
    "list_story_relation_types",
    "get_story_fact",
    "get_story_thread",
    "get_story_narrative_run",
    "list_story_setting_candidates",
    "list_story_audits",
    "list_story_findings",
    "get_story_delivery",
    "preview_story_delivery",
    "list_story_commits",
    "diff_story_commit",
}


LEGACY_CARD_READ_TOOLS = {
    "list_story_card_sets",
    "get_story_card_set",
    "draw_cards",
}


PROPOSAL_TOOLS = {
    "stage_entity_change",
    "stage_relationship_change",
    "stage_fact_change",
    "stage_thread_change",
    "stage_chapter_change",
    "stage_semantic_refactor",
    # AM21：资料候选也走 propose/审批，模型可见（采用与否由作者定）。
    "stage_material_change",
}

MODEL_VISIBLE_PROPOSAL_TOOLS = PROPOSAL_TOOLS - {"stage_chapter_change", "stage_semantic_refactor"}

LEGACY_REVIEW_TOOLS = {
    "stage_semantic_refactor",
    "stage_story_setting_candidates",
}


APPROVED_ACTIONS = {
    "create_story_narrative_run",
    "create_story_setting_run",
    "create_story_audit",
    "create_story_delivery",
}


LEGACY_DRAFT_TOOLS = {
    "list_story_draft_candidates",
    "stage_story_draft_candidate",
}


LEGACY_CARD_TOOLS = {
    "create_story_card_set",
    "update_story_card",
    "replace_story_card",
    "select_story_card",
    "discard_story_card_set",
}


AUTHOR_ONLY_NAMES = {
    "update_model_settings",
    "create_project",
    "delete_project",
    "restore_story_backup",
    "restore_story_commit",
    "apply_story_draft_candidate",
    "reject_story_draft_candidate",
    "run_story_job",
    "claim_story_job",
}


def _run(coro):
    return asyncio.run(coro)


def _story_context(tmp_path):
    note = tmp_path / "chapter.md"
    content = "# 第一章\n\n[[林默]]看见了[[顾遥]]。\n"
    note.write_text(content, encoding="utf-8")
    store = StoryStateStore(tmp_path, project_id="alpha")
    alice = store.create_entity(kind="character", name="林默")
    bob = store.create_entity(kind="character", name="顾遥")
    chapter = store.create_chapter(
        note_path="chapter.md",
        title="第一章",
        status="completed",
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        content_length=len(content),
        pov_entity_id=alice["id"],
        participant_entity_ids=[bob["id"]],
    )
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"]},
    )
    return store, context, alice, bob, chapter


def test_agent_registry_covers_core_story_capability_surface():
    registry = build_story_tool_registry()
    definitions = {definition.name: definition for definition in registry.definitions()}

    assert READ_TOOLS <= definitions.keys()
    assert PROPOSAL_TOOLS <= definitions.keys()
    assert APPROVED_ACTIONS <= definitions.keys()
    assert LEGACY_CARD_TOOLS <= definitions.keys()
    assert LEGACY_CARD_READ_TOOLS <= definitions.keys()
    assert AUTHOR_ONLY_NAMES.isdisjoint(definitions.keys())

    visible = {definition.name for definition in registry.visible_definitions()}
    assert READ_TOOLS | MODEL_VISIBLE_PROPOSAL_TOOLS | APPROVED_ACTIONS <= visible
    assert "stage_chapter_change" not in visible
    assert "stage_story_change" not in visible
    assert LEGACY_CARD_TOOLS.isdisjoint(visible)
    assert LEGACY_CARD_READ_TOOLS.isdisjoint(visible)
    assert LEGACY_DRAFT_TOOLS.isdisjoint(visible)
    assert LEGACY_REVIEW_TOOLS.isdisjoint(visible)
    assert "run_bash" not in visible


def test_ask_story_direction_is_an_agent_generated_story_direction_question(tmp_path):
    _store, context, _alice, _bob, chapter = _story_context(tmp_path)
    registry = build_story_tool_registry()
    definition = registry.get("ask_story_direction")

    assert definition.access == "read"
    assert definition.requires_approval is False

    with pytest.raises(ToolDeferred) as error:
        _run(
            definition.handler(
                context,
                definition.args_model(
                    chapter_id=chapter["id"],
                    question="这一章接下来要把时间错乱落在哪个具体选择上？",
                    options=[
                        "让林默先追查顾遥隐瞒的那段记忆",
                        "让灯光故障把两人困在旧车站",
                        "让林默主动承担一次无法撤回的代价",
                    ],
                ),
            )
        )

    metadata = error.value.metadata
    assert metadata["kind"] == "story_direction"
    assert metadata["question"].startswith("这一章")
    assert metadata["options"] == [
        "让林默先追查顾遥隐瞒的那段记忆",
        "让灯光故障把两人困在旧车站",
        "让林默主动承担一次无法撤回的代价",
    ]


def test_agent_domain_changes_are_typed_approved_proposals():
    registry = build_story_tool_registry()
    for name in PROPOSAL_TOOLS - {"stage_material_change"}:
        definition = registry.get(name)
        assert definition.access == "propose"
        assert definition.requires_approval is True

    material_candidate = registry.get("stage_material_change")
    assert material_candidate.access == "propose"
    assert material_candidate.requires_approval is False
    assert material_candidate.auto_commit_on_approval is False

    for name in APPROVED_ACTIONS:
        definition = registry.get(name)
        assert definition.access in {"mutate", "propose"}
        assert definition.requires_approval is True


def test_author_approved_canon_tools_remain_staged_for_author_commit():
    registry = build_story_tool_registry()
    for name in {
        "stage_entity_change",
        "stage_relationship_change",
        "stage_fact_change",
        "stage_thread_change",
    }:
        assert registry.get(name).auto_commit_on_approval is False


def test_agent_relationship_contract_normalizes_labels_and_exposes_relation_catalog(tmp_path):
    store, context, alice, bob, _chapter = _story_context(tmp_path)
    registry = build_story_tool_registry()

    catalog = _run(
        registry.get("list_story_relation_types").handler(
            context,
            registry.get("list_story_relation_types").args_model(),
        )
    )
    relation_ids = {item["id"] for item in catalog["relation_types"]}
    assert {"spouse", "parent_child", "friend"} <= relation_ids

    proposal = _run(
        registry.get("stage_relationship_change").handler(
            context,
            registry.get("stage_relationship_change").args_model(
                action="create",
                source_entity_id=alice["id"],
                target_entity_id=bob["id"],
                relation_type="夫妻",
            ),
        )
    )
    saved = store.get_proposal(proposal["proposal_id"])
    assert saved["payload"]["changes"]["relation_type"] == "spouse"

    committed = _commit_approved_story_proposal(context, proposal)
    assert committed["status"] == "committed"
    assert store.list_relationships()[0]["relation_type"] == "spouse"


def test_committed_entity_change_returns_the_created_entity_id(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={},
    )
    registry = build_story_tool_registry()
    proposal = _run(
        registry.get("stage_entity_change").handler(
            context,
            registry.get("stage_entity_change").args_model(
                action="create",
                kind="character",
                name="苏砚",
            ),
        )
    )

    committed = _commit_approved_story_proposal(context, proposal)
    entity_id = committed["affected"]["entity_id"]
    assert entity_id.startswith("ent_")
    assert store.get_entity(entity_id)["name"] == "苏砚"


def test_agent_writes_chapter_through_the_authorized_canon_path_without_a_draft_queue(tmp_path):
    store, context, _alice, _bob, chapter = _story_context(tmp_path)
    # 完整正文经过本次作者确认写入后，应同步完成章节生命周期状态。
    chapter = store.update_chapter(chapter["id"], status="planned")
    registry = build_story_tool_registry()
    definitions = {definition.name: definition for definition in registry.definitions()}
    visible = {definition.name for definition in registry.visible_definitions()}

    assert "write_chapter" in definitions
    assert "write_chapter" in visible
    assert "stage_story_draft_candidate" not in visible

    content = "# 第一章\n\n雾散开，灯塔露出黑色的轮廓。\n"
    with pytest.raises(Exception, match="write_chapter"):
        _run(
            definitions["write_file"].handler(
                context,
                definitions["write_file"].args_model(
                    path="chapter.md",
                    content=content,
                    expected_hash=hashlib.sha256(
                        (tmp_path / "chapter.md").read_bytes()
                    ).hexdigest(),
                ),
            )
        )
    args = definitions["write_chapter"].args_model(
        chapter_id=chapter["id"],
        content=content,
        expected_revision_id=chapter["current_revision_id"],
        author_message="作者确认写入本章正文",
    )
    preview = registry.preview_call(
        "write_chapter",
        context,
        args.model_dump(),
        operation_id="session-1:turn-1:chapter-write",
    )
    assert preview["canonical"] is True
    assert preview["target"] == "chapter.md"
    assert preview["chapter_status"] == {"before": "planned", "after": "completed"}
    assert "标记为已完成" in preview["summary"]
    assert "灯塔" in preview["diff"]

    context = replace(
        context,
        approval_baseline=preview["approval_baseline"],
        operation_id="session-1:turn-1:chapter-write",
    )
    result = _run(definitions["write_chapter"].handler(context, args))
    assert result["status"] == "committed"
    assert result["chapter"]["status"] == "completed"
    assert result["commit"]["id"]
    assert result["chapter"]["current_revision_id"] != chapter["current_revision_id"]
    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == content
    delivery = NarrativeStore(store).preview_delivery()
    assert delivery["status"] == "ready"
    assert not any(issue["code"] == "chapter_not_completed" for issue in delivery["issues"])
    assert NarrativeStore(store).list_candidates() == []


def test_legacy_chapter_proposal_tools_are_not_model_visible_in_any_authorization_mode(tmp_path):
    _store, context, _alice, _bob, _chapter = _story_context(tmp_path)
    registry = build_story_tool_registry()

    for authorization_mode in ("ask", "full"):
        mode_context = context.__class__(
            **{
                **context.__dict__,
                "authorization_mode": authorization_mode,
            }
        )
        visible = {definition.name for definition in registry.visible_definitions(mode_context)}
        assert "write_chapter" in visible
        assert "stage_chapter_change" not in visible
        assert "stage_story_change" not in visible

    # Keep the adapters registered so old persisted calls can be rejected or
    # migrated by the server, but never offer them as a current writing path.
    assert registry.get("stage_chapter_change").model_visible is False
    assert registry.get("stage_story_change").model_visible is False


def test_agent_context_tools_return_project_scoped_source_metadata(tmp_path):
    registry = build_story_tool_registry()
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=StoryStateStore(tmp_path, project_id="alpha"),
        notes_root=tmp_path,
        context_snapshot={"query": "钥匙", "scene": "chapter_generation", "scope": "project"},
    )

    result = _run(
        registry.get("search_story_context").handler(
            context,
            registry.get("search_story_context").args_model(query="钥匙", limit=5),
        )
    )

    assert result["project_id"] == "alpha"
    assert "input_fingerprint" in result
    assert "trace" in result
    assert "results" in result


def test_entity_proposal_does_not_modify_canon_before_author_commit(tmp_path):
    registry = build_story_tool_registry()
    store = StoryStateStore(tmp_path, project_id="alpha")
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={},
    )
    definition = registry.get("stage_entity_change")
    args = definition.args_model(action="create", kind="character", name="林默")

    proposal = _run(definition.handler(context, args))

    assert proposal["status"] == "pending"
    assert store.get_entity(proposal.get("entity_id", "")) is None
    assert store.list_proposals()[0]["status"] == "pending"


def test_read_tools_use_real_rag_semantic_review_and_delivery_adapters(tmp_path):
    store, context, alice, _bob, chapter = _story_context(tmp_path)
    registry = build_story_tool_registry()

    search = _run(
        registry.get("search_story_context").handler(
            context,
            registry.get("search_story_context").args_model(query="林默", limit=5),
        )
    )
    semantic = _run(
        registry.get("analyze_chapter_semantics").handler(
            context,
            registry.get("analyze_chapter_semantics").args_model(chapter_id=chapter["id"]),
        )
    )
    references = _run(
        registry.get("find_story_semantic_references").handler(
            context,
            registry.get("find_story_semantic_references").args_model(entity_id=alice["id"]),
        )
    )
    audit = _run(
        registry.get("create_story_audit").handler(
            context,
            registry.get("create_story_audit").args_model(chapter_id=chapter["id"]),
        )
    )
    delivery = _run(
        registry.get("preview_story_delivery").handler(
            context,
            registry.get("preview_story_delivery").args_model(format="markdown"),
        )
    )

    assert search["project_id"] == "alpha"
    assert search["input_fingerprint"]
    assert semantic["chapter_id"] == chapter["id"]
    assert references["references"]
    assert audit["audit"]["status"] == "verified"
    assert delivery["status"] == "ready"


def test_typed_domain_proposals_validate_and_remain_pending(tmp_path):
    store, context, alice, bob, chapter = _story_context(tmp_path)
    registry = build_story_tool_registry()

    relationship = _run(
        registry.get("stage_relationship_change").handler(
            context,
            registry.get("stage_relationship_change").args_model(
                action="create",
                source_entity_id=alice["id"],
                target_entity_id=bob["id"],
                relation_type="friend",
            ),
        )
    )
    fact = _run(
        registry.get("stage_fact_change").handler(
            context,
            registry.get("stage_fact_change").args_model(
                action="create",
                subject_entity_id=alice["id"],
                predicate="holds",
                object_value="一把旧钥匙",
            ),
        )
    )
    thread = _run(
        registry.get("stage_thread_change").handler(
            context,
            registry.get("stage_thread_change").args_model(
                action="create",
                title="钥匙的来历",
                chapter_ids=[chapter["id"]],
                entity_ids=[alice["id"]],
            ),
        )
    )
    chapter_change = _run(
        registry.get("stage_chapter_change").handler(
            context,
            registry.get("stage_chapter_change").args_model(
                action="update",
                chapter_id=chapter["id"],
                title="第一章（修订）",
                expected_revision_id=chapter["current_revision_id"],
            ),
        )
    )
    refactor = _run(
        registry.get("stage_semantic_refactor").handler(
            context,
            registry.get("stage_semantic_refactor").args_model(
                chapter_id=chapter["id"],
                entity_id=alice["id"],
                replacement="林默本人",
            ),
        )
    )

    assert {item["status"] for item in (relationship, fact, thread, chapter_change, refactor)} == {"pending"}
    assert store.get_relationship(relationship.get("relationship_id", "")) is None
    assert len(store.list_proposals()) == 5


def test_narrative_card_and_run_tools_use_durable_story_state(tmp_path):
    _store, context, _alice, _bob, chapter = _story_context(tmp_path)
    registry = build_story_tool_registry()
    create = registry.get("create_story_card_set")
    card_set = _run(
        create.handler(
            context,
            create.args_model(chapter_id=chapter["id"], count=2),
        )
    )
    card = card_set["cards"][0]
    select = registry.get("select_story_card")
    selected = _run(
        select.handler(
            context,
            select.args_model(card_set_id=card_set["card_set"]["id"], card_id=card["id"]),
        )
    )
    run = registry.get("create_story_narrative_run")
    queued = _run(
        run.handler(
            context,
            run.args_model(
                chapter_id=chapter["id"],
                kind="direction",
                card_set_id=card_set["card_set"]["id"],
                selected_card_id=card["id"],
            ),
        )
    )

    assert card_set["project_id"] == "alpha"
    assert selected["card_set"]["status"] == "selected"
    assert queued["provider_execution"] == "queued_for_author_or_worker"
    assert queued["run"]["status"] == "queued"
