from fastapi.testclient import TestClient

from backend import main
from backend import story_job_worker
from backend.ai import FakeProvider
from note_client import post_note


def test_model_catalog_endpoint_offloads_sync_provider_lookup(monkeypatch, tmp_path):
    from backend.http.routers import story_settings as story_settings_router

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    called = {}

    def fake_list_provider_models(*args, **kwargs):
        called["args"] = args
        called["kwargs"] = kwargs
        return {"status": "succeeded", "models": ["test-model"]}

    async def fake_to_thread(function, *args, **kwargs):
        called["offloaded_function"] = function
        return function(*args, **kwargs)

    monkeypatch.setattr(story_settings_router, "list_provider_models", fake_list_provider_models)
    monkeypatch.setattr(story_settings_router.asyncio, "to_thread", fake_to_thread)

    response = TestClient(main.app).post(
        "/api/story/model-settings/models",
        json={"provider": "deepseek", "model": "test-model"},
    )

    assert response.status_code == 200
    assert response.json()["models"] == ["test-model"]
    assert called["offloaded_function"] is fake_list_provider_models


def test_agentic_rag_settings_are_global_and_model_catalog_is_separate(monkeypatch, tmp_path):
    from backend.http.routers import context as context_router

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    primary_before = client.get("/api/story/model-settings")
    assert primary_before.status_code == 200

    configured = client.put(
        "/api/story/agentic-rag-settings",
        json={
            "enabled": True,
            "provider": "deepseek",
            "base_url": "https://rag.example/v1",
            "model": "deepseek-v4-flash",
            "timeout_seconds": 11,
            "context_window_override": 32768,
            "api_key": "agentic-rag-secret",
        },
    )
    assert configured.status_code == 200
    payload = configured.json()
    assert payload["role"] == "agentic_rag"
    assert payload["enabled"] is True
    assert payload["provider"] == "deepseek"
    assert payload["context_window"] == 32768
    assert payload["has_api_key"] is True
    assert "agentic-rag-secret" not in str(payload)

    primary_after = client.get("/api/story/model-settings")
    assert primary_after.status_code == 200
    assert primary_after.json()["provider"] == primary_before.json()["provider"]

    called = {}

    def fake_list_agentic_models(*args, **kwargs):
        called["args"] = args
        called["kwargs"] = kwargs
        return {"status": "succeeded", "provider": "deepseek", "models": ["rag-model"]}

    async def fake_to_thread(function, *args, **kwargs):
        called["offloaded_function"] = function
        return function(*args, **kwargs)

    monkeypatch.setattr(context_router, "list_agentic_rag_models", fake_list_agentic_models)
    monkeypatch.setattr(context_router.asyncio, "to_thread", fake_to_thread)
    models = client.post(
        "/api/story/agentic-rag-settings/models",
        json={"provider": "deepseek", "model": "rag-model"},
    )
    assert models.status_code == 200
    assert models.json()["models"] == ["rag-model"]
    assert called["offloaded_function"] is fake_list_agentic_models


def test_story_api_keeps_proposals_reviewable(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    project = client.get("/api/story/project")
    assert project.status_code == 200
    assert project.json()["id"] == "default"
    relation_types = client.get("/api/story/relation-types")
    assert relation_types.status_code == 200
    assert {item["id"] for item in relation_types.json()["relation_types"]} >= {"romantic", "hostile_to"}

    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Luna", "summary": "Keeps the map."},
    )
    archive = client.post(
        "/api/story/entities",
        json={"kind": "organization", "name": "The Archive"},
    )
    assert luna.status_code == archive.status_code == 200

    relationship = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna.json()["id"],
            "target_entity_id": archive.json()["id"],
            "relation_type": "hostile_to",
            "status": "disputed",
            "valid_from": "2026-01-01",
            "visibility": "pov-limited",
            "source": "author",
            "confidence": "confirmed",
            "source_stamp": "settings:1",
        },
    )
    assert relationship.status_code == 200
    assert relationship.json()["status"] == "disputed"
    assert relationship.json()["visibility"] == "pov-limited"
    assert relationship.json()["revision_id"] != "settings:1"
    assert relationship.json()["source_stamp"] == "settings:1"

    proposal = client.post(
        "/api/story/proposals",
        json={
            "kind": "relationship_candidate",
            "payload": {"relation_type": "trusts"},
            "source_revision": "chapter-1:2",
        },
    )
    assert proposal.status_code == 200
    assert proposal.json()["status"] == "pending"
    assert client.get("/api/story/proposals?status=pending").json()["proposals"]

    accepted = client.patch(
        f"/api/story/proposals/{proposal.json()['id']}",
        json={"status": "accepted"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"


def test_story_timeline_http_reads_phases_events_and_storyline_progress(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    left = client.post("/api/story/entities", json={"kind": "faction", "name": "潮线帮"}).json()
    right = client.post("/api/story/entities", json={"kind": "faction", "name": "盐帮"}).json()
    relationship = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": left["id"],
            "target_entity_id": right["id"],
            "relation_type": "allied_with",
            "status": "active",
        },
    ).json()
    early = client.post("/api/story/positions", json={"label": "结盟", "ordinal": 10}).json()
    rift = client.post("/api/story/positions", json={"label": "决裂", "ordinal": 20}).json()
    unknown = client.post("/api/story/positions", json={"label": "时点不明"}).json()
    first_phase = client.post(
        f"/api/story/relationships/{relationship['id']}/episodes",
        json={"status": "active", "start_position_id": early["id"], "end_position_id": rift["id"]},
    )
    second_phase = client.post(
        f"/api/story/relationships/{relationship['id']}/episodes",
        json={"status": "ended", "start_position_id": rift["id"]},
    )
    assert first_phase.status_code == second_phase.status_code == 200

    at_early = client.get(
        f"/api/story/relationships/{relationship['id']}/episode-at",
        params={"position_id": early["id"]},
    )
    at_rift = client.get(
        f"/api/story/relationships/{relationship['id']}/episode-at",
        params={"position_id": rift["id"]},
    )
    at_unknown = client.get(
        f"/api/story/relationships/{relationship['id']}/episode-at",
        params={"position_id": unknown["id"]},
    )
    assert [at_early.json()["status"], at_rift.json()["status"]] == ["active", "ended"]
    assert at_unknown.json()["status"] == "unknown"
    assert at_unknown.json()["episode"] is None
    current_projection = client.get("/api/story/relationships", params={"entity_id": left["id"]})
    assert current_projection.json()["relationships"][0]["status"] == "active"

    late = client.post("/api/story/positions", json={"label": "兑现", "ordinal": 30}).json()
    plant_event = client.post(
        "/api/story/events",
        json={"title": "账簿缺了一角", "position_id": early["id"]},
    ).json()
    progress_event = client.post(
        "/api/story/events",
        json={"title": "账簿被送到旧港", "position_id": rift["id"]},
    ).json()
    payoff_event = client.post(
        "/api/story/events",
        json={"title": "账簿被翻出", "position_id": late["id"], "occurrence": "planned"},
    ).json()
    planted = client.post("/api/story/threads", json={"title": "盐帮的债"}).json()
    payoff = client.post("/api/story/threads", json={"title": "潮线帮的船"}).json()
    node_specs = [
        (planted, "plant", plant_event, early),
        (planted, "progress", progress_event, rift),
        (payoff, "plant", plant_event, early),
        (payoff, "progress", progress_event, rift),
        (payoff, "payoff", payoff_event, late),
    ]
    nodes = [
        client.post(
            f"/api/story/threads/{thread['id']}/nodes",
            json={"stage": stage, "event_id": event["id"], "position_id": position["id"]},
        )
        for thread, stage, event, position in node_specs
    ]
    assert all(response.status_code == 200 for response in nodes)
    assert nodes[-1].json()["occurrence"] == "planned"
    assert {nodes[0].json()["event_id"], nodes[2].json()["event_id"]} == {plant_event["id"]}
    assert len(client.get("/api/story/events").json()["events"]) == 3
    roadmap = client.get(f"/api/story/threads/{payoff['id']}/roadmap").json()
    assert roadmap["stages"] == {
        "plant": [nodes[2].json()["id"]],
        "progress": [nodes[3].json()["id"]],
        "payoff": [nodes[4].json()["id"]],
    }
    progress = client.get(
        f"/api/story/threads/{payoff['id']}/progress-at",
        params={"position_id": late["id"], "only_occurred": "true"},
    ).json()
    assert progress["stages_present"] == ["plant", "progress"]
    assert nodes[4].json()["id"] in progress["deferred"]


def test_story_thread_patch_requires_author_confirmation_and_commits_current_revision(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post(
        "/api/story/threads",
        json={"title": "灯塔的钥匙", "summary": "钥匙尚未找到"},
    )
    assert created.status_code == 200
    thread = created.json()

    unauthorized = client.patch(
        f"/api/story/threads/{thread['id']}",
        json={
            "expected_revision_id": thread["revision_id"],
            "summary": "未经作者确认的改动",
            "message": "更新伏笔摘要",
        },
    )
    assert unauthorized.status_code == 400
    assert unauthorized.json()["detail"]["code"] == "author_confirmation_required"
    assert client.get(f"/api/story/threads/{thread['id']}").json()["summary"] == "钥匙尚未找到"
    assert client.get("/api/story/commits").json()["commits"] == []

    missing_version = client.patch(
        f"/api/story/threads/{thread['id']}",
        json={"confirm": True, "summary": "没有版本的改动", "message": "更新伏笔摘要"},
    )
    assert missing_version.status_code == 400
    assert missing_version.json()["detail"]["code"] == "expected_revision_required"
    assert client.get(f"/api/story/threads/{thread['id']}").json()["summary"] == "钥匙尚未找到"
    assert client.get("/api/story/commits").json()["commits"] == []

    forged_version = client.patch(
        f"/api/story/threads/{thread['id']}",
        json={
            "confirm": True,
            "expected_revision_id": thread["revision_id"],
            "revision_id": "rev_forged",
            "summary": "客户端伪造版本",
            "message": "更新伏笔摘要",
        },
    )
    assert forged_version.status_code == 400
    assert forged_version.json()["detail"]["code"] == "revision_id_is_server_managed"
    assert client.get(f"/api/story/threads/{thread['id']}").json()["summary"] == "钥匙尚未找到"

    other_project = client.post(
        "/api/story/projects",
        json={"project_id": "beta", "name": "Beta story"},
    )
    assert other_project.status_code == 200
    cross_project = client.patch(
        f"/api/story/threads/{thread['id']}?project_id=beta",
        json={
            "confirm": True,
            "expected_revision_id": thread["revision_id"],
            "summary": "跨项目覆盖",
            "message": "不应写入另一个项目",
        },
    )
    assert cross_project.status_code == 404
    assert client.get("/api/story/commits?project_id=beta").json()["commits"] == []

    store = main.get_story_store(None)
    concurrent = store.update_thread(
        thread["id"],
        expected_revision_id=thread["revision_id"],
        summary="作者同时找到线索",
    )
    stale = client.patch(
        f"/api/story/threads/{thread['id']}",
        json={
            "confirm": True,
            "expected_revision_id": thread["revision_id"],
            "expected_updated_at": thread["updated_at"],
            "summary": "覆盖并发更改",
            "message": "更新伏笔摘要",
        },
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "revision_conflict"
    assert store.list_commits() == []

    saved = client.patch(
        f"/api/story/threads/{thread['id']}",
        json={
            "confirm": True,
            "expected_revision_id": concurrent["revision_id"],
            "expected_updated_at": concurrent["updated_at"],
            "status": "resolved",
            "summary": "在旧港找到钥匙",
            "message": "收束灯塔钥匙伏笔",
        },
    )
    assert saved.status_code == 200
    updated = saved.json()
    assert updated["summary"] == "在旧港找到钥匙"
    assert updated["status"] == "resolved"
    assert updated["revision_id"] != concurrent["revision_id"]
    commit_id = updated["story_commit"]["id"]
    commit = client.get(f"/api/story/commits/{commit_id}")
    assert commit.status_code == 200
    committed_thread = next(row for row in commit.json()["snapshot"]["threads"] if row["id"] == thread["id"])
    assert committed_thread["summary"] == "在旧港找到钥匙"
    assert committed_thread["revision_id"] == updated["revision_id"]


def test_agent_thread_update_stays_staged_until_author_accepts_and_records_commit(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    thread = client.post(
        "/api/story/threads",
        json={"title": "失踪的航海图", "summary": "只剩一角", "status": "open"},
    ).json()
    proposal = client.post(
        "/api/story/proposals",
        json={
            "kind": "thread_update",
            "source_revision": "agent-context-r4",
            "payload": {
                "action": "update",
                "thread_id": thread["id"],
                "expected_revision_id": thread["revision_id"],
                "changes": {
                    "title": "失踪的航海图",
                    "summary": "船长在旧港找到了另一半",
                    "status": "open",
                    "entity_ids": [],
                    "chapter_ids": [],
                    "source_stamp": "agent-proposal",
                    "metadata": {},
                },
            },
        },
    )
    assert proposal.status_code == 200
    assert proposal.json()["status"] == "pending"
    assert client.get(f"/api/story/threads/{thread['id']}").json()["summary"] == "只剩一角"
    assert client.get("/api/story/commits").json()["commits"] == []

    accepted = client.patch(
        f"/api/story/proposals/{proposal.json()['id']}",
        json={"status": "accepted"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "committed"
    updated = client.get(f"/api/story/threads/{thread['id']}").json()
    assert updated["summary"] == "船长在旧港找到了另一半"
    commits = client.get("/api/story/commits").json()["commits"]
    assert len(commits) == 1
    commit = client.get(f"/api/story/commits/{commits[0]['id']}").json()
    committed_thread = next(row for row in commit["snapshot"]["threads"] if row["id"] == thread["id"])
    assert committed_thread["summary"] == updated["summary"]


def test_story_thread_patch_rolls_back_when_story_commit_cannot_be_created(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    thread = client.post(
        "/api/story/threads",
        json={"title": "潮声里的名字", "summary": "还没人认出声音"},
    ).json()
    store = main.get_story_store(None)

    def reject_commit(**_kwargs):
        raise main.StoryStateError("commit storage unavailable")

    monkeypatch.setattr(store, "create_commit", reject_commit)
    response = client.patch(
        f"/api/story/threads/{thread['id']}",
        json={
            "confirm": True,
            "expected_revision_id": thread["revision_id"],
            "expected_updated_at": thread["updated_at"],
            "summary": "她终于认出了那声音",
            "message": "揭开潮声身份",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "commit storage unavailable"
    current = store.get_thread(thread["id"])
    assert current["summary"] == "还没人认出声音"
    assert current["revision_id"] == thread["revision_id"]
    assert store.list_commits() == []


def test_story_api_applies_author_confirmed_entity_proposal_once(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    entity = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "顾宁"},
    ).json()
    proposal = client.post(
        "/api/story/proposals",
        json={
            "kind": "entity_update",
            "payload": {
                "action": "update",
                "entity_id": entity["id"],
                "changes": {"summary": "灯塔守望者"},
                "expected_revision_id": entity["revision_id"],
                "expected_updated_at": entity["updated_at"],
            },
            "before": entity,
            "source_revision": "agent-context",
            "commit_message": "补充顾宁人物摘要",
        },
    )
    assert proposal.status_code == 200

    applied = client.patch(
        f"/api/story/proposals/{proposal.json()['id']}",
        json={"status": "accepted"},
    )

    assert applied.status_code == 200
    assert applied.json()["status"] == "committed"
    assert client.get(f"/api/story/entities/{entity['id']}").json()["summary"] == "灯塔守望者"


def test_story_api_exposes_entity_options_and_diagnostics(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "顾宁", "aliases": ["Luna"], "summary": "灯塔地图的保管人"},
    ).json()
    archive = client.post(
        "/api/story/entities",
        json={"kind": "organization", "name": "灯塔会"},
    ).json()

    types = client.get("/api/story/entity-types")
    assert types.status_code == 200
    assert {item["id"] for item in types.json()["entity_types"]} >= {"character", "organization"}

    options = client.get("/api/story/entities", params={"q": "luna", "limit": 10})
    assert options.status_code == 200
    assert options.json()["options"][0]["id"] == luna["id"]
    assert client.get(f"/api/story/entities/{luna['id']}").json()["name"] == "顾宁"

    relationship = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna["id"],
            "target_entity_id": archive["id"],
            "relation_type": "member_of",
        },
    )
    assert relationship.status_code == 200
    diagnostics = client.get("/api/story/diagnostics")
    assert diagnostics.status_code == 200
    assert diagnostics.json()["diagnostics"][0]["code"] == "insufficient_evidence"

    updated = client.patch(
        f"/api/story/relationships/{relationship.json()['id']}",
        json={
            "expected_revision_id": relationship.json()["revision_id"],
            "status": "ended",
            "valid_to": "2030-01-01",
            "evidence": [{"source": "chapter-3.md", "quote": "They parted."}],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "ended"
    assert updated.json()["revision_id"] != relationship.json()["revision_id"]

    conflict = client.patch(
        f"/api/story/relationships/{relationship.json()['id']}",
        json={"expected_revision_id": relationship.json()["revision_id"], "status": "active"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "revision_conflict"


def test_story_api_rejects_incompatible_relation_endpoints(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    character = client.post("/api/story/entities", json={"kind": "character", "name": "Luna"}).json()
    organization = client.post("/api/story/entities", json={"kind": "organization", "name": "灯塔会"}).json()

    response = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": organization["id"],
            "target_entity_id": character["id"],
            "relation_type": "romantic",
        },
    )
    assert response.status_code == 400
    assert "endpoint kinds" in response.json()["detail"]


def test_story_api_round_trips_structured_evidence(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    luna = client.post("/api/story/entities", json={"kind": "character", "name": "Luna"}).json()
    mira = client.post("/api/story/entities", json={"kind": "character", "name": "Mira"}).json()

    relationship = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": luna["id"],
            "target_entity_id": mira["id"],
            "relation_type": "friend",
            "evidence": [{
                "source": " chapter-1.md ",
                "locator": " paragraph:3 ",
                "quote": " They shared the map. ",
            }],
        },
    )
    assert relationship.status_code == 200
    assert relationship.json()["evidence"] == [{
        "source": "chapter-1.md",
        "locator": "paragraph:3",
        "quote": "They shared the map.",
    }]

    invalid = client.patch(
        f"/api/story/relationships/{relationship.json()['id']}",
        json={
            "expected_revision_id": relationship.json()["revision_id"],
            "evidence": [{"quote": "A source is missing."}],
        },
    )
    assert invalid.status_code == 400
    assert "evidence source" in invalid.json()["detail"]


def test_story_api_can_checkpoint_and_restore_story_state(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Luna", "summary": "Before"},
    ).json()
    checkpoint = client.post("/api/story/commits", json={"message": "Initial story state"})
    assert checkpoint.status_code == 200

    updated = client.patch(
        f"/api/story/entities/{luna['id']}",
        json={"summary": "After", "expected_revision_id": luna["revision_id"]},
    )
    assert updated.status_code == 200
    restored = client.post(f"/api/story/commits/{checkpoint.json()['id']}/restore", json={})
    assert restored.status_code == 200
    assert restored.json()["commit"]["message"] == f"Restore {checkpoint.json()['id']}"
    assert client.get(f"/api/story/entities/{luna['id']}").json()["summary"] == "Before"


def test_story_api_can_create_and_open_a_project(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    created = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story", "description": "Separate manuscript."},
    )
    assert created.status_code == 200
    assert created.json()["id"] == "alpha"
    # Project discovery is now read-only: creating alpha must not manufacture
    # the legacy default placeholder as a second visible project.
    assert {project["id"] for project in client.get("/api/story/projects").json()["projects"]} == {"alpha"}

    luna = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "Luna"},
    )
    assert luna.status_code == 200
    assert client.get("/api/story/project?project_id=alpha").json()["name"] == "Alpha story"
    assert client.get("/api/story/entities?project_id=default").json()["entities"] == []
    assert client.get("/api/story/entities?project_id=alpha").json()["entities"][0]["name"] == "Luna"


def test_story_api_exposes_reviewable_narrative_director_and_delivery(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "completed"},
    )
    assert chapter.status_code == 200
    chapter = chapter.json()

    card_set = client.post(
        "/api/story/card-sets",
        json={"chapter_id": chapter["id"], "seed": 11, "count": 3},
    )
    assert card_set.status_code == 200
    payload = card_set.json()
    assert payload["card_set"]["project_id"] == "default"
    card = payload["cards"][0]

    locked = client.patch(
        f"/api/story/card-sets/{payload['card_set']['id']}/cards/{card['id']}",
        json={"locked": True},
    )
    assert locked.status_code == 200
    assert locked.json()["locked"] is True

    selected = client.post(
        f"/api/story/card-sets/{payload['card_set']['id']}/select",
        json={"card_id": card["id"]},
    )
    assert selected.status_code == 200
    assert selected.json()["card_set"]["status"] == "selected"

    run = client.post(
        "/api/story/narrative-runs",
        json={
            "chapter_id": chapter["id"],
            "kind": "draft",
            "card_set_id": payload["card_set"]["id"],
            "selected_card_id": card["id"],
            "author_instruction": "保持克制。",
        },
    )
    assert run.status_code == 200
    assert run.json()["status"] == "queued"
    assert run.json()["input"]["chapter_revision_id"] == chapter["current_revision_id"]

    staged = client.post(
        f"/api/story/narrative-runs/{run.json()['id']}/stage-draft",
        json={"title": "第一章候选", "content": "灯塔从雾里露出轮廓。"},
    )
    assert staged.status_code == 200
    candidate = staged.json()
    applied = client.post(f"/api/story/draft-candidates/{candidate['id']}/apply", json={})
    assert applied.status_code == 200
    assert "灯塔" in applied.json()["chapter"]["content"]

    delivery = client.post("/api/story/deliveries", json={"format": "markdown", "title": "雾中灯塔"})
    assert delivery.status_code == 200
    assert delivery.json()["status"] == "generated"
    assert delivery.json()["chapter_order"] == ["01.md"]
    assert delivery.json()["manifest"]["revisions"][chapter["id"]]
    downloaded = client.get(f"/api/story/deliveries/{delivery.json()['id']}/download")
    assert downloaded.status_code == 200
    assert "第一章" in downloaded.text


def test_story_api_blocks_delivery_until_every_chapter_is_completed(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "草稿", "status": "drafting"},
    ).json()
    preview = client.get("/api/story/deliveries/preview", params={"format": "html"})
    assert preview.status_code == 200
    assert preview.json()["status"] == "blocked"
    assert preview.json()["issues"][0]["chapter_id"] == chapter["id"]
    response = client.post("/api/story/deliveries", json={"format": "html"})
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "delivery_blocked"


def test_story_api_returns_stable_narrative_error_codes(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "正文", "status": "drafting"},
    ).json()
    card_set = client.post(
        "/api/story/card-sets",
        json={"chapter_id": chapter["id"], "expected_revision_id": "wrong", "count": 3},
    )
    assert card_set.status_code == 409
    assert card_set.json()["detail"]["code"] == "card_stale"

    preview = client.post("/api/story/deliveries/preview", json={"format": "markdown"})
    assert preview.status_code == 200
    assert preview.json()["preflight"]["blocking"]


def test_story_api_generates_reviewable_setting_candidates(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda _store: FakeProvider(
            '{"candidates":[{"kind":"entity","payload":{"kind":"character","name":"顾宁","summary":"守灯人"},"risks":[{"code":"unconfirmed","severity":"warning"}]},{"kind":"entity","payload":{"kind":"world","name":"雾港","summary":"被潮雾包围的港城"},"risks":[]},{"kind":"relationship","payload":{"source_name":"顾宁","target_name":"雾港","relation_type":"hostile_to","direction":"directed","notes":"雾港拒绝放行"},"risks":[]}]}'
        ),
    )
    client = TestClient(main.app)

    generated = client.post(
        "/api/story/setting-runs",
        json={"run": True, "author_instruction": "生成一个人物和一个世界锚点"},
    )
    assert generated.status_code == 200
    run = generated.json()
    assert run["kind"] == "setting"
    assert run["status"] == "succeeded"
    assert len(run["candidates"]) == 3
    assert run["context_fingerprint"]

    listed = client.get("/api/story/setting-candidates", params={"run_id": run["id"]})
    assert listed.status_code == 200
    candidates = listed.json()["candidates"]
    assert all(item["status"] == "staged" for item in candidates)
    assert all(item["freshness"]["state"] == "fresh" for item in candidates)
    assert client.get("/api/story/entities").json()["entities"] == []

    entity_candidates = [item for item in candidates if item["kind"] == "entity"]
    relationship_candidate = next(item for item in candidates if item["kind"] == "relationship")
    for index, candidate in enumerate(entity_candidates):
        applied = client.post(
            f"/api/story/setting-candidates/{candidate['id']}/apply",
            json={"author_message": f"作者确认 {candidate['payload']['name']}"},
        )
        assert applied.status_code == 200
        assert applied.json()["candidate"]["status"] == "applied"
        assert applied.json()["entity"]["name"] == candidate["payload"]["name"]
        assert applied.json()["commit"]["message"]
        if index == 0:
            refreshed = client.get("/api/story/setting-candidates", params={"run_id": run["id"]})
            assert refreshed.status_code == 200
            staged = [item for item in refreshed.json()["candidates"] if item["status"] == "staged"]
            assert staged
            assert all(item["freshness"]["state"] == "stale" for item in staged)

    relationship = client.post(
        f"/api/story/setting-candidates/{relationship_candidate['id']}/apply",
        json={"author_message": "作者确认关系候选"},
    )
    assert relationship.status_code == 200
    assert relationship.json()["relationship"]["source"] == "ai-proposal"


def test_story_api_keeps_invalid_setting_output_failed(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store: FakeProvider('{"candidates":[]}'))
    client = TestClient(main.app)

    response = client.post("/api/story/setting-runs", json={"run": True})
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["error"]["code"] == "invalid_model_output"
    assert response.json()["candidates"] == []


def test_story_project_catalog_keeps_implicit_default_unclaimed_until_author_claims_it(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    # Legacy callers can still materialize the compatibility default, but the
    # project catalog must not present it as an author-created project.
    legacy_default = client.get("/api/story/project")
    assert legacy_default.status_code == 200
    assert legacy_default.json()["id"] == "default"
    created = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Legacy character"},
    )
    assert created.status_code == 200

    catalog = client.get("/api/story/projects")
    assert catalog.status_code == 200
    assert catalog.json()["projects"] == []
    assert [item["id"] for item in catalog.json()["unclaimed_projects"]] == ["default"]

    claimed = client.post(
        "/api/story/projects/default/claim",
        json={"name": "灯塔之后", "description": "认领旧故事数据"},
    )
    assert claimed.status_code == 200
    assert claimed.json()["name"] == "灯塔之后"
    assert claimed.json()["is_implicit"] in (False, 0)

    catalog = client.get("/api/story/projects").json()
    assert [item["id"] for item in catalog["projects"]] == ["default"]
    assert catalog["unclaimed_projects"] == []


def test_locale_catalog_marks_storyide_fallback_surfaces():
    client = TestClient(main.app)

    response = client.get("/api/locales")
    assert response.status_code == 200
    locales = {locale["code"]: locale for locale in response.json()["locales"]}
    assert locales["en-US"]["storyide_ready"] is True
    assert locales["en-US"]["storyide_fallback"] is False
    assert locales["zh-CN"]["storyide_ready"] is True
    assert locales["zh-CN"]["storyide_fallback"] is False
    assert locales["de-DE"]["storyide_ready"] is False
    assert locales["de-DE"]["storyide_fallback"] is True


def test_story_api_exposes_read_only_checkpoint_diff(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    luna = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "Luna", "summary": "Before"},
    ).json()
    checkpoint = client.post("/api/story/commits", json={"message": "Initial"}).json()
    client.patch(
        f"/api/story/entities/{luna['id']}",
        json={"summary": "After", "expected_revision_id": luna["revision_id"]},
    )

    response = client.get(f"/api/story/commits/{checkpoint['id']}/diff")
    assert response.status_code == 200
    assert response.json()["entities"]["changed"][0]["after"]["summary"] == "After"


def test_project_document_roots_are_isolated(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    )
    assert created.status_code == 200

    note = post_note(client,
        "/api/notes/chapters%2Fopening.md?project_id=alpha",
        json={"content": "Luna enters the archive."},
    )
    assert note.status_code == 200
    assert client.get("/api/notes?project_id=alpha").json()["notes"][0]["path"] == "chapters/opening.md"
    assert client.get("/api/notes?project_id=default").json()["notes"] == []


def test_project_document_indexes_are_isolated(monkeypatch, tmp_path, vendored_export_assets):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha story"},
    ).status_code == 200

    assert post_note(client,
        "/api/notes/alpha.md?project_id=alpha",
        json={"content": "---\ntags: [alpha]\n---\n\nLuna enters the archive."},
    ).status_code == 200
    assert post_note(client,
        "/api/notes/default.md?project_id=default",
        json={"content": "---\ntags: [default]\n---\n\nMira enters the garden."},
    ).status_code == 200

    alpha_tags = client.get("/api/tags?project_id=alpha").json()["tags"]
    default_tags = client.get("/api/tags?project_id=default").json()["tags"]
    assert alpha_tags == {"alpha": 1}
    assert default_tags == {"default": 1}

    alpha_search = client.get("/api/search", params={"q": "archive", "project_id": "alpha"})
    default_search = client.get("/api/search", params={"q": "archive", "project_id": "default"})
    assert [item["path"] for item in alpha_search.json()["results"]] == ["alpha.md"]
    assert default_search.json()["results"] == []

    shared = client.post("/api/share/alpha.md?project_id=alpha", json={"theme": "light"})
    assert shared.status_code == 200
    token = shared.json()["token"]
    assert "project_id=alpha" in shared.json()["url"]
    served = client.get(f"/share/{token}?project_id=alpha")
    assert served.status_code == 200
    # 服务出去的页面只引用本机资源：运行时不向 CDN 伸手。
    assert "/static/vendor/marked/marked.min.js" in served.text
    assert "cdn.jsdelivr.net" not in served.text
    assert client.get(f"/share/{token}").status_code == 404
