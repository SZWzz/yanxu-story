from __future__ import annotations

import sqlite3

from backend.story_rag_index_repository import RagIndexRepository
from backend.story_rag_index_schema import ensure_index_schema
from backend.story_state import StoryStateStore


def test_derived_story_rag_index_tables_live_in_the_knowledge_database(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")

    RagIndexRepository(store).ensure_schema()

    with store._connect() as story_connection:
        story_tables = {
            str(row[0])
            for row in story_connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    with sqlite3.connect(store.knowledge_db_path) as knowledge_connection:
        knowledge_tables = {
            str(row[0])
            for row in knowledge_connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert "story_rag_index_heads" in knowledge_tables
    assert "story_rag_index_documents" in knowledge_tables
    assert "story_rag_index_vectors" in knowledge_tables
    assert "story_rag_index_tokens" in knowledge_tables
    assert not {
        "story_rag_index_heads",
        "story_rag_index_documents",
        "story_rag_index_vectors",
        "story_rag_index_tokens",
    } & story_tables


def test_legacy_story_rag_index_rows_move_to_the_knowledge_database(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    with store._connect() as story_connection:
        ensure_index_schema(story_connection)
        story_connection.execute(
            """INSERT INTO story_rag_index_heads
               (project_id, schema_version, root_key, config_id, space_id, dimensions,
                active_generation, building_generation, revision, phase, build_job_id, updated_at)
               VALUES (?, 1, 'root', 'config', 'space', 2, 'generation-a', NULL, 7,
                       'ready', NULL, '2026-10-08T00:00:00Z')""",
            ("alpha",),
        )

    RagIndexRepository(store).ensure_schema()

    with sqlite3.connect(store.knowledge_db_path) as knowledge_connection:
        migrated = knowledge_connection.execute(
            "SELECT active_generation, revision FROM story_rag_index_heads WHERE project_id = ?",
            ("alpha",),
        ).fetchone()
    with store._connect() as story_connection:
        source = story_connection.execute(
            "SELECT 1 FROM story_rag_index_heads WHERE project_id = ?",
            ("alpha",),
        ).fetchone()

    assert migrated == ("generation-a", 7)
    assert source is None


def test_knowledge_mount_opens_only_the_current_project_generation_and_exact_source(tmp_path):
    import hashlib

    from backend.knowledge_mount import KnowledgeMount

    root = tmp_path / "vault"
    notes = root / "notes"
    notes.mkdir(parents=True)
    source_path = notes / "tower.md"
    source_text = "灯塔的灯每晚转过三次。"
    source_path.write_text(source_text, encoding="utf-8")
    store = StoryStateStore(root, project_id="alpha")
    repository = RagIndexRepository(store)
    repository.ensure_schema()
    repository.begin_generation(
        generation_id="generation-1",
        root_key="root-alpha",
        config_id="config-v1",
        space_id="space-v1",
        dimensions=4,
        expected_revision=0,
    )
    repository.publish_generation(
        generation_id="generation-1",
        expected_revision=0,
        expected_config_id="config-v1",
        manifest_hash=repository.staged_manifest_hash("generation-1"),
    )
    mount = KnowledgeMount(
        store=store,
        notes_root=notes,
        project_id="alpha",
        scope_policy={"scope": "author", "viewer_entity_id": ""},
        read_capabilities={"search", "open"},
    )
    fingerprint = hashlib.sha256(source_text.encode("utf-8")).hexdigest()

    opened = mount.open(
        source_id="note:tower.md",
        expected_fingerprint=fingerprint,
        expected_generation="generation-1",
        max_bytes=8,
    )

    assert opened["status"] == "opened"
    assert opened["project_id"] == "alpha"
    assert opened["source_generation"] == "generation-1"
    assert opened["content_fingerprint"] == fingerprint
    assert opened["excerpt"] == source_text.encode("utf-8")[:8].decode("utf-8", errors="ignore")
    assert opened["partial"] is True

    source_path.write_text("灯塔已经熄灭。", encoding="utf-8")
    stale = mount.open(
        source_id="note:tower.md",
        expected_fingerprint=fingerprint,
        expected_generation="generation-1",
    )
    assert stale["status"] == "stale"
    assert "excerpt" not in stale


def test_knowledge_mount_search_is_bounded_and_carries_its_generation(tmp_path, monkeypatch):
    from backend.knowledge_mount import KnowledgeMount

    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    calls = []

    def retrieve(_notes_root, requested_store, query, **kwargs):
        calls.append((requested_store.project_id, query, kwargs))
        return {"project_id": requested_store.project_id, "results": [{"id": "note:a.md"}]}

    monkeypatch.setattr("backend.knowledge_mount.retrieve_story_context", retrieve)
    mount = KnowledgeMount(
        store=store,
        notes_root=tmp_path / "vault" / "notes",
        project_id="alpha",
        scope_policy={"scope": "author"},
        read_capabilities={"search"},
    )

    result = mount.search("灯塔", limit=2)

    assert calls[0][0:2] == ("alpha", "灯塔")
    assert calls[0][2]["limit"] == 2
    assert result["project_id"] == "alpha"
    assert result["source_generation"] is None
    assert result["results"] == [{"id": "note:a.md"}]


def test_retrieval_worker_uses_its_own_sqlite_connection_and_project(tmp_path):
    import asyncio

    from backend.agent_tool_context import _search_story_context
    from backend.agent_tool_contracts import AgentToolContext
    from backend.agent_tool_schemas import SearchStoryContextArgs

    notes = tmp_path / "notes"
    notes.mkdir()
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    first = alpha.create_entity(kind="place", name="灯塔_ALPHA")
    second = beta.create_entity(kind="place", name="灯塔_BETA")

    def context(store):
        return AgentToolContext(
            project_id=store.project_id, session_id="session", turn_id="turn", run_id="run", attempt_id="attempt",
            store=store, notes_root=notes, workspace_root=notes, context_snapshot={"scope": "author"},
        )

    async def scenario():
        # The caller's SQLite connection is thread-bound. It must never be
        # copied into the retrieval worker, even when two projects run together.
        with alpha.connection_scope() as caller_connection:
            results = await asyncio.gather(*[
                _search_story_context(context(store), SearchStoryContextArgs(query="灯塔", limit=10))
                for store in (alpha, beta)
            ])
            assert caller_connection.execute("SELECT 1").fetchone()[0] == 1
        return results

    results = asyncio.run(scenario())
    for result, own, other in zip(results, (first, second), (second, first)):
        assert own["id"] in str(result)
        assert other["id"] not in str(result)
