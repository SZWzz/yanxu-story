import sqlite3

from backend.story_state import StoryStateStore


def test_story_state_is_scoped_to_project_and_persists(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    project = alpha.get_project()
    assert project["id"] == "alpha"

    hero = alpha.create_entity(
        kind="character",
        name="Luna",
        summary="A cartographer who distrusts inherited maps.",
        aliases=["Lu"],
    )
    rival = alpha.create_entity(kind="organization", name="The Archive")
    relationship = alpha.create_relationship(
        source_entity_id=hero["id"],
        target_entity_id=rival["id"],
        relation_type="rival",
        evidence=[{"source": "chapter-1.md", "quote": "She burned the map."}],
    )

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    assert reopened.list_entities()[0]["name"] == "Luna"
    assert reopened.list_relationships()[0]["id"] == relationship["id"]

    beta = StoryStateStore(tmp_path, project_id="beta")
    assert beta.list_entities() == []
    assert beta.list_relationships() == []


def test_relationship_rules_reject_unregistered_types_and_reverse_time(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")

    try:
        store.create_relationship(
            source_entity_id=source["id"],
            target_entity_id=target["id"],
            relation_type="invented_relation",
        )
    except ValueError as error:
        assert "unregistered" in str(error)
    else:
        raise AssertionError("unregistered relation type was accepted")

    try:
        store.create_relationship(
            source_entity_id=source["id"],
            target_entity_id=target["id"],
            relation_type="rival",
            valid_from="2030-01-02",
            valid_to="2030-01-01",
        )
    except ValueError as error:
        assert "valid_from" in str(error)
    else:
        raise AssertionError("reverse relationship time was accepted")


def test_ai_outputs_are_staged_as_proposals(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")

    proposal = store.create_proposal(
        kind="relationship_candidate",
        payload={"source": "Luna", "target": "The Archive", "type": "opposes"},
        source_revision="chapter-1:3",
    )

    assert proposal["status"] == "pending"
    assert store.list_proposals()[0]["payload"] == {
        "source": "Luna",
        "target": "The Archive",
        "type": "opposes",
    }

    try:
        store.create_proposal(kind="relationship_candidate", payload={"type": "friend"})
    except ValueError as error:
        assert "source_revision" in str(error)
    else:
        raise AssertionError("proposal without an input revision was accepted")


def test_entity_query_contract_and_relation_endpoint_rules(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(
        kind="character",
        name="顾宁",
        aliases=["Luna"],
        summary="灯塔地图的保管人",
    )
    archive = store.create_entity(kind="organization", name="灯塔会")

    options = store.list_entity_options(query="luna")
    assert options == [
        {
            "id": luna["id"],
            "project_id": "alpha",
            "kind": "character",
            "label": "顾宁",
            "aliases": ["Luna"],
            "definition": "灯塔地图的保管人",
            "status": "active",
            "matched_by": "alias",
        }
    ]

    member = store.create_relationship(
        source_entity_id=luna["id"],
        target_entity_id=archive["id"],
        relation_type="member_of",
    )
    assert member["source_entity_id"] == luna["id"]

    try:
        store.create_relationship(
            source_entity_id=archive["id"],
            target_entity_id=luna["id"],
            relation_type="romantic",
        )
    except ValueError as error:
        assert "endpoint kinds" in str(error)
    else:
        raise AssertionError("incompatible relationship endpoints were accepted")


def test_deterministic_diagnostics_report_missing_evidence(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")
    store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="friend",
    )

    diagnostics = store.list_diagnostics()
    assert diagnostics[0]["code"] == "insufficient_evidence"
    assert diagnostics[0]["severity"] == "info"
    assert diagnostics[0]["relationship_id"]


def test_relationship_update_is_revision_bound(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")
    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="friend",
        revision_id="settings:1",
    )

    updated = store.update_relationship(
        relationship["id"],
        expected_revision_id="settings:1",
        status="ended",
        valid_to="2030-01-01",
        evidence=[{"source": "chapter-3.md", "quote": "They parted."}],
        revision_id="settings:2",
    )
    assert updated["id"] == relationship["id"]
    assert updated["status"] == "ended"
    assert updated["revision_id"] == "settings:2"
    assert updated["evidence"][0]["source"] == "chapter-3.md"

    try:
        store.update_relationship(
            relationship["id"],
            expected_revision_id="settings:1",
            status="active",
            revision_id="settings:3",
        )
    except ValueError as error:
        assert "revision conflict" in str(error)
    else:
        raise AssertionError("stale relationship update was accepted")


def test_relationship_evidence_is_structured_and_requires_a_source(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    source = store.create_entity(kind="character", name="Luna")
    target = store.create_entity(kind="character", name="Mira")

    relationship = store.create_relationship(
        source_entity_id=source["id"],
        target_entity_id=target["id"],
        relation_type="friend",
        evidence=[
            {
                "source": " chapter-1.md ",
                "locator": " paragraph:3 ",
                "quote": " They shared the map. ",
                "revision_id": " notes:7 ",
            }
        ],
    )
    assert relationship["evidence"] == [
        {
            "source": "chapter-1.md",
            "locator": "paragraph:3",
            "quote": "They shared the map.",
            "revision_id": "notes:7",
        }
    ]

    try:
        store.update_relationship(
            relationship["id"],
            expected_revision_id="initial",
            evidence=[{"quote": "A source is missing."}],
        )
    except ValueError as error:
        assert "evidence source" in str(error)
    else:
        raise AssertionError("evidence without a source was accepted")


def test_story_commit_restore_creates_a_new_history_node(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    hero = store.create_entity(kind="character", name="Luna", summary="Before")
    first = store.create_commit(message="Initial story state")

    store.update_entity(hero["id"], summary="After")
    store.create_entity(kind="place", name="The Archive")
    second = store.create_commit(message="Add the archive")

    restored = store.restore_commit(first["id"])
    assert restored["commit"]["message"] == f"Restore {first['id']}"
    assert restored["commit"]["parent_id"]
    assert store.get_entity(hero["id"])["summary"] == "Before"
    assert [entity["name"] for entity in store.list_entities()] == ["Luna"]
    assert {commit["id"] for commit in store.list_commits()} >= {
        first["id"],
        second["id"],
        restored["checkpoint"]["id"],
        restored["commit"]["id"],
    }


def test_entity_update_is_revision_bound(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="Luna", summary="Before")
    updated = store.update_entity(
        entity["id"],
        expected_updated_at=entity["updated_at"],
        summary="After",
    )
    assert updated["summary"] == "After"

    try:
        store.update_entity(
            entity["id"],
            expected_updated_at=entity["updated_at"],
            summary="Stale write",
        )
    except ValueError as error:
        assert "revision conflict" in str(error)
    else:
        raise AssertionError("stale entity update was accepted")


def test_project_catalog_can_create_and_open_isolated_projects(tmp_path):
    default = StoryStateStore(tmp_path, project_id="default")
    alpha = default.create_project(
        project_id="alpha",
        name="Alpha story",
        description="A separate manuscript.",
    )
    assert alpha["id"] == "alpha"
    assert {project["id"] for project in default.list_projects()} == {"default", "alpha"}

    opened = StoryStateStore(tmp_path, project_id="alpha")
    assert opened.get_project()["name"] == "Alpha story"
    opened.create_entity(kind="character", name="Luna")
    assert StoryStateStore(tmp_path, project_id="default").list_entities() == []

    try:
        default.create_project(project_id="alpha", name="Duplicate")
    except ValueError as error:
        assert "already exists" in str(error)
    else:
        raise AssertionError("duplicate project was accepted")


def test_project_catalog_can_delete_named_project_without_touching_default(tmp_path):
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="Alpha story")
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    alpha.create_entity(kind="character", name="Luna")
    alpha.create_thread(title="Open thread")

    deleted = catalog.delete_project("alpha")

    assert deleted["id"] == "alpha"
    assert {project["id"] for project in catalog.list_projects()} == {"default"}
    assert not alpha.project_has_story_data("alpha")
    assert StoryStateStore(tmp_path, project_id="default").get_project()["id"] == "default"

    try:
        catalog.delete_project("default")
    except ValueError as error:
        assert "default project" in str(error)
    else:
        raise AssertionError("the default project was deleted")


def test_project_delete_cleans_agent_runtime_tables(tmp_path):
    from backend.agent import AgentStore
    from backend.agent_runtime_store import AgentRuntimeStore

    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="agent-delete", name="Agent delete")
    scoped = StoryStateStore(tmp_path, project_id="agent-delete")
    session = AgentStore(scoped).create_session("agent-delete")
    runtime = AgentRuntimeStore(scoped)
    created = runtime.create_logical_run(
        project_id="agent-delete",
        session_id=session["id"],
        prompt="只属于待删除项目",
        request_id="delete-runtime-1",
    )
    runtime.create_operation(
        project_id="agent-delete",
        run_id=created["run"]["id"],
        kind="test",
        args_hash="hash",
        idempotency_key="delete-operation-1",
    )

    deleted = catalog.delete_project("agent-delete")

    assert deleted["deleted"] is True
    with catalog._connect() as connection:
        for table in (
            "agent_sessions",
            "agent_runs",
            "agent_run_attempts",
            "agent_events",
            "agent_event_sequences",
            "agent_operations",
            "agent_runtime_requests",
        ):
            assert connection.execute(
                f"SELECT COUNT(*) FROM {table} WHERE project_id = ?", ("agent-delete",)
            ).fetchone()[0] == 0
    assert catalog.get_project(create_if_missing=False)["id"] == "default"


def test_legacy_marker_only_marks_the_configured_implicit_project(tmp_path):
    state_dir = tmp_path / ".storyide"
    state_dir.mkdir()
    db_path = state_dir / "story.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO projects (id, name, description, created_at, updated_at)
            VALUES ('alpha', 'Untitled Story', '', '2026-01-01', '2026-01-01');
            """
        )

    store = StoryStateStore(tmp_path, project_id="alpha")
    assert store.get_project()["is_implicit"] == 0


def test_story_commit_diff_compares_a_checkpoint_with_current_state(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    luna = store.create_entity(kind="character", name="Luna", summary="Before")
    base = store.create_commit(message="Initial story state")

    store.update_entity(luna["id"], summary="After")
    store.create_entity(kind="place", name="The Archive")
    diff = store.diff_commit(base["id"])

    assert diff["base_commit_id"] == base["id"]
    assert diff["target_commit_id"] is None
    assert diff["entities"]["added"][0]["name"] == "The Archive"
    assert diff["entities"]["changed"][0]["before"]["summary"] == "Before"
    assert diff["entities"]["changed"][0]["after"]["summary"] == "After"
