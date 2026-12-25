from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from backend.agent_core.messages import create_initial_system_message, to_tool_declaration
from backend.agent_core.types import Model, UserMessage
from backend.agent_harness import instructions_for
from backend.agent_runtime.runner import CoreHarness
from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore


@pytest.fixture()
def read_harness(tmp_path: Path):
    store = StoryStateStore(tmp_path, project_id="sr04")
    store.create_project(project_id="sr04", name="SR04")
    # The requested chapter is a real project record with body text. The fixture
    # deliberately has no relation/thread/time facts, so the model must use the
    # declared read chain and report missing evidence honestly.
    chapter_text = "顾宁走进城门，停在街口。"
    (tmp_path / "chapter-3.md").write_text(chapter_text, encoding="utf-8")
    chapter = store.create_chapter(
        note_path="chapter-3.md",
        title="第三章",
        content_hash=hashlib.sha256(chapter_text.encode("utf-8")).hexdigest(),
        content_length=len(chapter_text),
    )
    store.create_entity(kind="character", name="顾宁")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="auto")
    turn = journal.create_turn(session["id"], request_id="sr04", prompt="查第三章")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="sr04-worker")
    context = AgentToolContext(
        project_id="sr04",
        session_id=session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        store=store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        authorization_mode="auto",
        operation_journal=journal,
        defer_unapproved=True,
        context_snapshot={
            "scope": "author",
            "chapter_id": chapter["id"],
            "chapter_title": "第三章",
        },
    )
    registry = build_story_tool_registry()
    context = replace(context, available_tool_names=frozenset(d.name for d in registry.visible_definitions(context)))
    harness = CoreHarness(
        registry,
        stream_fn=None,
        model=Model(id="fixture", provider="test", context_window=16_384, max_output_tokens=2_048),
        routing_mode="routed",
        semantic_priority="rules_only",
    )
    return store, harness, context, registry


@pytest.mark.parametrize(
    "prompt",
    [
        "帮我查下第三章人物关系",
        "看看第三章里几个人是什么关系",
        "核对第三章人物之间的关联",
        "第三章涉及的人物彼此有什么关系？只查别改",
    ],
)
def test_character_relation_variants_fit_the_minimal_read_chain(read_harness, prompt):
    _store, harness, context, registry = read_harness
    harness.model = replace(harness.model, context_window=12_000)

    exposed, tools, manifest = asyncio.run(harness._prepare_exposure(context, prompt))

    names = {tool.name for tool in tools}
    assert {"read_chapter", "list_story_relationships", "get_story_relationship"} <= names
    assert not ({"write_chapter", "write_entity_change", "write_relationship_change"} & names)
    assert manifest.schema_estimated_tokens <= exposed.context_snapshot["_tool_routing_capacity"][
        "max_schema_estimated_tokens"
    ]
    assert set(manifest.selected_tool_names) == names
    assert len(names) < len(registry.visible_definitions(context))


def test_small_window_prioritizes_required_read_chain_over_optional_delegation(read_harness):
    _store, harness, context, _registry = read_harness
    harness.model = replace(harness.model, context_window=12_000)

    exposed, tools, manifest = asyncio.run(
        harness._prepare_exposure(context, "帮我查下第三章人物关系")
    )

    names = {tool.name for tool in tools}
    assert {"read_chapter", "list_story_relationships", "get_story_relationship"} <= names
    assert "delegate_readonly_analysis" not in names
    assert manifest.discovery_calls == 0
    # 3_525 (was 3_592 before get_entity_resources moved to optional
    # materials.read.resources and request_tool_capabilities description was
    # tightened to keep story.style/story.style.propose inside the small window);
    # the 3600 ceiling is unchanged and still enforced.
    assert manifest.schema_estimated_tokens == 3_525
    assert manifest.schema_estimated_tokens <= exposed.context_snapshot[
        "_tool_routing_capacity"
    ]["max_schema_estimated_tokens"] == 3_600
    assert set(manifest.selected_tool_names) == names

    system_message = create_initial_system_message(
        instructions_for(exposed), [to_tool_declaration(tool) for tool in tools]
    )
    report = harness._inspect_payload(
        harness.model,
        [system_message, UserMessage(content="帮我查下第三章人物关系")],
        {"reasoning": None},
    )
    assert report["fit"] is True
    assert report["estimated_total"] <= harness.model.context_window


def test_too_small_window_reports_capacity_limit_without_faking_relationship_readiness(read_harness):
    _store, harness, context, _registry = read_harness
    harness.model = replace(harness.model, context_window=10_000)

    exposed, tools, manifest = asyncio.run(
        harness._prepare_exposure(context, "帮我查下第三章人物关系")
    )

    names = {tool.name for tool in tools}
    assert "list_story_relationships" not in names
    assert "materials.read.relationships" in manifest.unavailable_capability_ids
    assert manifest.discovery_calls == 0
    assert manifest.schema_estimated_tokens <= exposed.context_snapshot[
        "_tool_routing_capacity"
    ]["max_schema_estimated_tokens"]
    assert not (names & {"write_chapter", "write_entity_change", "write_relationship_change"})


@pytest.mark.parametrize(
    ("prompt", "expected_read_tools"),
    [
        ("查第三章事件的时间顺序，只读，不要改", {"get_story_time_model", "query_story_state"}),
        ("检查第三章的伏笔及其前后照应，只读", {"list_story_threads", "get_story_thread"}),
    ],
)
def test_timeline_and_foreshadowing_requests_hit_their_read_schemas(
    read_harness, prompt, expected_read_tools
):
    _store, harness, context, _registry = read_harness

    _exposed, tools, _manifest = asyncio.run(harness._prepare_exposure(context, prompt))
    names = {tool.name for tool in tools}

    assert "read_chapter" in names
    assert expected_read_tools <= names
    assert not ({"write_chapter", "write_entity_change", "write_relationship_change"} & names)

