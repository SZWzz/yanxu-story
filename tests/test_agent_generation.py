from __future__ import annotations

from backend.agent import AgentService, AgentStore
from backend.agent_policy import AgentPolicy
from backend.agent_runtime_store import AgentRuntimeStore
from backend.agent_tools import AgentToolRegistry, TOOL_SPECS
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore


GENERATION_TOOLS = {
    "plan_workflow",
    "generate_setting_candidates",
    "draw_cards",
    "generate_direction",
    "generate_outline",
    "generate_draft",
    "review_continuity",
}


def _registry(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    AgentRuntimeStore(store)
    agent_store = AgentStore(store)
    service = AgentService(agent_store, project_store=store, notes_root=tmp_path)
    runtime_policy = AgentPolicy(
        project_id="alpha",
        session_id="session",
        run_id="agent-run",
        attempt_id="attempt",
    )
    registry = AgentToolRegistry(
        service=service,
        context={
            "project_id": "alpha",
            "chapter_id": "chapter-1",
            "revision_id": "revision-1",
            "fingerprint": "context-1",
            "sources": [],
            "retrieval": {},
            "reranker": {},
        },
        policy=runtime_policy,
        notes_root=tmp_path,
    )
    return store, registry


def test_generation_tools_are_visible_sequential_and_have_no_authority_args() -> None:
    forbidden = {"project_id", "approval_id", "actor", "idempotency_key", "confirm", "override_args"}
    assert GENERATION_TOOLS <= TOOL_SPECS.keys()
    for name in GENERATION_TOOLS:
        spec = TOOL_SPECS[name]
        assert spec.permission == "generate"
        assert spec.sequential is True
        assert set(spec.args_model.model_fields).isdisjoint(forbidden)


def test_generation_task_replay_is_idempotent_and_does_not_write_chapter_or_canon(tmp_path) -> None:
    store, registry = _registry(tmp_path)
    chapter = store.create_chapter(
        note_path="chapters/one.md",
        title="第一章",
        content_hash="empty",
        content_length=0,
    )
    store.create_entity(kind="character", name="顾宁")
    narrative = NarrativeStore(store, notes_root=tmp_path)
    card_set = narrative.create_card_set(chapter_id=chapter["id"], count=1)
    selected = narrative.select_card(card_set["card_set"]["id"], card_set["cards"][0]["id"])
    before_content = (tmp_path / "chapters" / "one.md").read_text(encoding="utf-8") if (tmp_path / "chapters" / "one.md").exists() else ""

    args = {
        "chapter_id": chapter["id"],
        "card_set_id": selected["card_set"]["id"],
        "selected_card_id": selected["card_set"]["selected_card_id"],
        "instruction": "保持冷峻节奏",
    }
    first = registry.execute("generate_direction", args)
    second = registry.execute("generate_direction", args)

    assert first["status"] == "queued"
    assert first["run"]["id"] == second["run"]["id"]
    assert first["run"]["job"]["id"] == second["run"]["job"]["id"]
    assert first["run"]["context_manifest"]["project_id"] == "alpha"
    assert first["run"]["context_manifest"]["generation_request"]["tool_name"] == "generate_direction"
    assert len(narrative.list_runs(chapter_id=chapter["id"])) == 1
    assert len(registry.service.project_store.list_entities()) == 1
    assert (tmp_path / "chapters" / "one.md").exists() is False or (tmp_path / "chapters" / "one.md").read_text(encoding="utf-8") == before_content


def test_draw_cards_replay_does_not_create_duplicate_card_sets(tmp_path) -> None:
    store, registry = _registry(tmp_path)
    chapter = store.create_chapter(
        note_path="chapters/cards.md",
        title="卡片章",
        content_hash="empty",
        content_length=0,
    )
    registry.context.update({"chapter_id": chapter["id"], "revision_id": chapter["current_revision_id"]})
    args = {"chapter_id": chapter["id"], "count": 2, "instruction": "保留悬念"}

    first = registry.execute("draw_cards", args)
    second = registry.execute("draw_cards", args)

    assert first["card_set"]["id"] == second["card_set"]["id"]
    assert len(NarrativeStore(store, notes_root=tmp_path).list_card_sets(chapter_id=chapter["id"])) == 1
    assert store.list_entities() == []


def test_setting_generation_is_queued_without_synchronously_running_a_provider(tmp_path) -> None:
    store, registry = _registry(tmp_path)
    result = registry.execute(
        "generate_setting_candidates",
        {"instruction": "补充一条世界规则", "query": "世界"},
    )

    assert result["status"] == "queued"
    assert result["candidates"] == []
    assert result["run"]["job"]["status"] == "queued"
    assert store.list_entities() == []
    assert store.list_relationships() == []
    assert store.list_facts() == []
    assert store.list_threads() == []


def test_context_exposes_project_inventory_and_rag_channel_provenance(tmp_path) -> None:
    store = StoryStateStore(tmp_path, project_id="alpha")
    agent_store = AgentStore(store)
    service = AgentService(agent_store, project_store=store, notes_root=tmp_path)
    (tmp_path / "人物.md").write_text("# 人物\n", encoding="utf-8")
    (tmp_path / "故事线.md").write_text("# 故事线\n", encoding="utf-8")

    snapshot = service.context_snapshot({"scope": "project", "query": "灯塔"})

    summary = snapshot["project_summary"]
    assert summary["documents"]["entities"]["exists"] is True
    assert summary["documents"]["entities"]["fingerprint"]
    assert summary["documents"]["threads"]["exists"] is True
    assert summary["entities"]["exists"] is False
    assert set(snapshot["retrieval"]["channels"]) >= {"lexical", "dense", "graph", "backlink"}
    assert "reranker" in snapshot


def test_context_inventory_includes_current_chapter_body_pov_participants_and_contract(tmp_path) -> None:
    from backend.story_documents import ChapterDocumentAdapter

    store = StoryStateStore(tmp_path, project_id="alpha")
    agent_store = AgentStore(store)
    service = AgentService(agent_store, project_store=store, notes_root=tmp_path)
    pov = store.create_entity(kind="character", name="顾宁")
    participant = store.create_entity(kind="character", name="示例人物")
    chapter = ChapterDocumentAdapter(tmp_path, store).create(
        note_path="chapters/one.md",
        title="灯塔",
        content="顾宁在暴雨里推开灯塔的铁门。",
        pov_entity_id=pov["id"],
        participant_entity_ids=[participant["id"]],
        contract={"objective": "找到入口", "must_include": ["铁门"]},
    )

    summary = service.context_snapshot({"chapter_id": chapter["id"]})["project_summary"]
    current = next(item for item in summary["chapters"]["current"] if item["id"] == chapter["id"])

    assert summary["chapters"]["exists"] is True
    assert current["pov_entity_id"] == pov["id"]
    assert current["participant_entity_ids"] == [participant["id"]]
    assert current["contract"] == {"objective": "找到入口", "must_include": ["铁门"]}
    assert "暴雨" in current["content_summary"]
