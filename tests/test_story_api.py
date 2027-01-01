import hashlib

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


def test_agentic_rag_settings_api_round_trips_reasoning_effort(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    configured = client.put(
        "/api/story/agentic-rag-settings",
        json={
            "provider": "glm",
            "base_url": "https://open.bigmodel.cn/api/paas/v4",
            "model": "glm-4.7-flash",
            "reasoning_effort": "enabled",
        },
    )

    assert configured.status_code == 200
    assert configured.json()["reasoning_effort"] == "enabled"
    assert {option["value"] for option in configured.json()["reasoning_effort_options"]} == {"none", "enabled"}
    reloaded = client.get("/api/story/agentic-rag-settings")
    assert reloaded.status_code == 200
    assert reloaded.json()["reasoning_effort"] == "enabled"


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


def test_oversized_story_record_write_is_rejected_before_persistence(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    subject = client.post(
        "/api/story/entities", json={"kind": "character", "name": "尺寸边界人物"}
    ).json()
    store = main.get_story_store(None)

    response = client.post(
        "/api/story/facts",
        json={
            "subject_entity_id": subject["id"],
            "predicate": "holds",
            "object_value": "oversized",
            "evidence": [{"source": "chapter.md", "quote": "证" * 180_000}],
        },
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "request_too_large"
    assert not [row for row in store.list_facts() if row["subject_entity_id"] == subject["id"]]


def test_oversized_story_evidence_page_returns_actionable_error_without_truncation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    subject = client.post(
        "/api/story/entities", json={"kind": "character", "name": "大证据人物"}
    ).json()
    main.get_story_store(None).create_fact(
        subject_entity_id=subject["id"],
        predicate="remembers",
        object_value="a secret",
        evidence=[{"source": "chapter.md", "quote": "长证据" * 100_000}],
    )

    response = client.get("/api/story/facts", params={"subject_entity_id": subject["id"]})

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "response_too_large"
    assert "smaller page" in response.json()["detail"]["message"]
    assert "长证据".encode("utf-8") not in response.content


def test_story_entity_patch_syncs_its_marked_document_and_rejects_the_old_revision(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    created = client.post(
        "/api/story/entities",
        json={"kind": "character", "name": "林九", "summary": "旧简介"},
    )
    assert created.status_code == 200
    original = created.json()

    updated = client.patch(
        f"/api/story/entities/{original['id']}",
        json={"summary": "新简介", "expected_revision_id": original["revision_id"]},
    )
    assert updated.status_code == 200
    payload = updated.json()
    assert payload["summary"] == "新简介"
    assert payload["revision_id"] != original["revision_id"]
    assert payload["document_sync"]["path"] == "人物.md"
    assert payload["document_sync"]["changed"] is True
    assert payload["document_sync"]["operation_id"]

    document = client.get("/api/notes/人物.md").json()["content"]
    assert document.count(f"<!-- storyide:entity:{original['id']} -->") == 1
    assert "- 简介：新简介" in document
    assert "- 简介：旧简介" not in document

    stale = client.patch(
        f"/api/story/entities/{original['id']}",
        json={"summary": "过期覆盖", "expected_revision_id": original["revision_id"]},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "revision_conflict"
    assert client.get(f"/api/story/entities/{original['id']}").json()["summary"] == "新简介"


def test_story_entity_patch_without_a_source_stays_structured_and_reports_no_document(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    store = main.get_story_store(None)
    original = store.create_entity(kind="character", name="林九", summary="旧简介")
    assert not (tmp_path / "人物.md").exists()
    client = TestClient(main.app)

    updated = client.patch(
        f"/api/story/entities/{original['id']}",
        json={"summary": "新简介", "expected_revision_id": original["revision_id"]},
    )

    assert updated.status_code == 200
    assert updated.json()["summary"] == "新简介"
    assert updated.json()["document_sync"] == {
        "path": None,
        "changed": False,
        "operation_id": None,
        "chapter_revision_id": None,
    }
    assert not (tmp_path / "人物.md").exists()


def test_story_relationship_patch_syncs_its_marked_document_and_rejects_the_old_revision(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    source = client.post("/api/story/entities", json={"kind": "character", "name": "林九"}).json()
    target = client.post("/api/story/entities", json={"kind": "organization", "name": "灯塔会"}).json()
    created = client.post(
        "/api/story/relationships",
        json={
            "source_entity_id": source["id"],
            "target_entity_id": target["id"],
            "relation_type": "member_of",
            "status": "active",
        },
    )
    assert created.status_code == 200
    original = created.json()

    updated = client.patch(
        f"/api/story/relationships/{original['id']}",
        json={"status": "ended", "expected_revision_id": original["revision_id"]},
    )

    assert updated.status_code == 200, updated.text
    payload = updated.json()
    assert payload["revision_id"] != original["revision_id"]
    assert payload["document_sync"]["path"] == "关系.md"
    assert payload["document_sync"]["changed"] is True
    assert payload["document_sync"]["operation_id"]
    document = client.get("/api/notes/关系.md").json()["content"]
    assert document.count(f"<!-- storyide:relationship:{original['id']} -->") == 1
    assert "- 状态：已结束" in document
    assert "- 状态：有效" not in document

    stale = client.patch(
        f"/api/story/relationships/{original['id']}",
        json={"status": "active", "expected_revision_id": original["revision_id"]},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "revision_conflict"
    assert client.get(f"/api/story/relationships?entity_id={source['id']}").json()["relationships"][0]["status"] == "ended"


def test_story_relationship_detail_is_project_scoped_for_conflict_reconciliation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    for project_id in ("alpha", "beta"):
        assert client.post(
            "/api/story/projects", json={"project_id": project_id, "name": project_id.title()}
        ).status_code == 200
    source = client.post(
        "/api/story/entities?project_id=alpha", json={"kind": "character", "name": "关系端甲"}
    ).json()
    target = client.post(
        "/api/story/entities?project_id=alpha", json={"kind": "character", "name": "关系端乙"}
    ).json()
    relation = client.post(
        "/api/story/relationships?project_id=alpha",
        json={"source_entity_id": source["id"], "target_entity_id": target["id"], "relation_type": "friend"},
    ).json()

    current = client.get(f"/api/story/relationships/{relation['id']}?project_id=alpha")
    cross_project = client.get(f"/api/story/relationships/{relation['id']}?project_id=beta")

    assert current.status_code == 200
    assert current.json()["id"] == relation["id"]
    assert current.json()["project_id"] == "alpha"
    assert cross_project.status_code == 404


def test_story_cognition_listing_is_project_scoped_and_paginated(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "Alpha"},
    ).status_code == 200
    assert client.post(
        "/api/story/projects",
        json={"project_id": "beta", "name": "Beta"},
    ).status_code == 200

    alpha = client.post("/api/story/entities?project_id=alpha", json={"kind": "character", "name": "林九"}).json()
    beta = client.post("/api/story/entities?project_id=beta", json={"kind": "character", "name": "林九"}).json()
    alpha_store = main.get_story_store("alpha")
    beta_store = main.get_story_store("beta")
    alpha_rows = [
        alpha_store.record_cognition(
            alpha["id"], record_type="entity", record_id=alpha["id"], stance="knows", content=f"alpha-{index}"
        )
        for index in range(55)
    ]
    beta_store.record_cognition(
        beta["id"], record_type="entity", record_id=beta["id"], stance="knows", content="beta-only"
    )

    page = client.get(
        "/api/story/cognitions",
        params={"project_id": "alpha", "knower_entity_id": alpha["id"], "limit": 2, "offset": 1},
    )

    assert page.status_code == 200
    assert [row["id"] for row in page.json()["cognitions"]] == [row["id"] for row in alpha_rows[1:3]]
    assert page.json()["has_more"] is True
    assert page.json()["page"] == {"limit": 2, "offset": 1}
    assert all(row["project_id"] == "alpha" for row in page.json()["cognitions"])
    assert all(row["knower_name"] == "林九" for row in page.json()["cognitions"])

    default_page = client.get(
        "/api/story/cognitions", params={"project_id": "alpha", "knower_entity_id": alpha["id"]}
    )
    assert len(default_page.json()["cognitions"]) == 50
    assert default_page.json()["has_more"] is True

    maximum_page = client.get(
        "/api/story/cognitions",
        params={"project_id": "alpha", "knower_entity_id": alpha["id"], "limit": 200},
    )
    assert len(maximum_page.json()["cognitions"]) == 55
    assert maximum_page.json()["has_more"] is False

    rejected = client.get(
        "/api/story/cognitions",
        params={"project_id": "alpha", "knower_entity_id": alpha["id"], "limit": 201},
    )
    assert rejected.status_code == 400


def test_story_relationship_fact_and_event_lists_are_project_scoped_and_paginated(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    for project_id in ("alpha", "beta"):
        assert client.post(
            "/api/story/projects", json={"project_id": project_id, "name": project_id.title()}
        ).status_code == 200

    alpha_source = client.post(
        "/api/story/entities?project_id=alpha", json={"kind": "character", "name": "甲"}
    ).json()
    alpha_target = client.post(
        "/api/story/entities?project_id=alpha", json={"kind": "organization", "name": "乙"}
    ).json()
    alpha_targets = [alpha_target] + [
        client.post(
            "/api/story/entities?project_id=alpha",
            json={"kind": "organization", "name": f"乙{index}"},
        ).json()
        for index in range(2)
    ]
    beta_source = client.post(
        "/api/story/entities?project_id=beta", json={"kind": "character", "name": "丙"}
    ).json()
    beta_target = client.post(
        "/api/story/entities?project_id=beta", json={"kind": "character", "name": "丁"}
    ).json()

    alpha_store = main.get_story_store("alpha")
    beta_store = main.get_story_store("beta")
    for index in range(3):
        alpha_store.create_relationship(
            source_entity_id=alpha_source["id"], target_entity_id=alpha_targets[index]["id"],
            relation_type="member_of", notes=f"alpha relationship {index}",
        )
        alpha_store.create_fact(
            subject_entity_id=alpha_source["id"], predicate="owns", object_value=f"alpha fact {index}"
        )
        alpha_store.create_event(title=f"alpha event {index}")
    beta_store.create_relationship(
        source_entity_id=beta_source["id"], target_entity_id=beta_target["id"], relation_type="friend"
    )
    beta_store.create_fact(
        subject_entity_id=beta_source["id"], predicate="owns", object_value="beta fact"
    )
    beta_store.create_event(title="beta event")

    cases = (
        ("relationships", alpha_store.list_relationships(), "relationships"),
        ("facts", alpha_store.list_facts(), "facts"),
        ("events", alpha_store.list_events(), "events"),
    )
    for route, expected, key in cases:
        page = client.get(
            f"/api/story/{route}", params={"project_id": "alpha", "limit": 2, "offset": 1}
        )
        assert page.status_code == 200
        payload = page.json()
        assert [row["id"] for row in payload[key]] == [row["id"] for row in expected[1:3]]
        assert payload["has_more"] is False
        assert payload["page"] == {"limit": 2, "offset": 1}
        assert all(row["project_id"] == "alpha" for row in payload[key])

        first = client.get(
            f"/api/story/{route}", params={"project_id": "alpha", "limit": 2, "offset": 0}
        )
        assert first.json()["has_more"] is True
        assert [row["id"] for row in first.json()[key]] == [row["id"] for row in expected[:2]]

    oversized = client.get("/api/story/events", params={"project_id": "alpha", "limit": 201})
    assert oversized.status_code == 400


def test_story_event_detail_is_project_scoped_for_storyline_reconciliation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    for project_id in ("alpha", "beta"):
        assert client.post(
            "/api/story/projects", json={"project_id": project_id, "name": project_id.title()}
        ).status_code == 200
    event = main.get_story_store("alpha").create_event(title="只属于甲项目的事件")

    visible = client.get(
        f"/api/story/events/{event['id']}", params={"project_id": "alpha"}
    )
    hidden = client.get(
        f"/api/story/events/{event['id']}", params={"project_id": "beta"}
    )
    missing = client.get("/api/story/events/unknown", params={"project_id": "alpha"})

    assert visible.status_code == 200
    assert visible.json()["title"] == "只属于甲项目的事件"
    assert hidden.status_code == missing.status_code == 404


def test_secondary_story_lists_share_the_bounded_offset_page_contract(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post("/api/story/projects", json={"project_id": "alpha", "name": "Alpha"}).status_code == 200
    entities = [
        client.post(
            "/api/story/entities?project_id=alpha",
            json={"kind": "character", "name": f"人物{index}"},
        ).json()
        for index in range(3)
    ]
    store = main.get_story_store("alpha")
    threads = [store.create_thread(title=f"故事线{index}") for index in range(3)]
    positions = [store.create_position(label=f"位置{index}", ordinal=index) for index in range(3)]
    relationship = store.create_relationship(
        source_entity_id=entities[0]["id"], target_entity_id=entities[1]["id"], relation_type="friend"
    )
    episodes = [
        store.add_relationship_episode(relationship["id"], status="active", notes=f"阶段{index}")
        for index in range(3)
    ]
    nodes = [
        store.add_thread_node(threads[0]["id"], stage="plant", note=f"节点{index}")
        for index in range(3)
    ]
    facts = [
        store.create_fact(
            subject_entity_id=entities[0]["id"], predicate="owns", object_value=f"事实{index}"
        )
        for index in range(3)
    ]
    disclosures = [
        store.record_disclosure(
            record_type="fact", record_id=fact["id"], audience="reader", position_id=positions[index]["id"]
        )
        for index, fact in enumerate(facts)
    ]
    grants = [
        store.add_visibility_grant(
            record_type="fact", record_id=facts[0]["id"], entity_id=entity["id"]
        )
        for entity in entities
    ]
    catalogs = [store.create_catalog(name=f"目录{index}") for index in range(3)]
    members = [
        store.add_catalog_member(catalogs[0]["id"], record_type="entity", record_id=entity["id"])
        for entity in entities
    ]

    cases = (
        ("/api/story/threads", "threads", store.list_threads()),
        ("/api/story/positions", "positions", store.list_positions()),
        (f"/api/story/relationships/{relationship['id']}/episodes", "episodes", store.list_relationship_episodes(relationship["id"])),
        (f"/api/story/threads/{threads[0]['id']}/nodes", "nodes", store.list_thread_nodes(threads[0]["id"])),
        ("/api/story/disclosures", "disclosures", store.list_disclosures()),
        ("/api/story/visibility-grants", "grants", store.list_visibility_grants()),
        ("/api/story/catalogs", "catalogs", store.list_catalogs()),
        (f"/api/story/catalogs/{catalogs[0]['id']}/members", "members", store.list_catalog_members(catalogs[0]["id"])),
    )
    for route, key, expected in cases:
        page = client.get(route, params={"project_id": "alpha", "limit": 2, "offset": 1})
        assert page.status_code == 200, (route, page.text)
        payload = page.json()
        assert [row["id"] for row in payload[key]] == [row["id"] for row in expected[1:3]], route
        assert payload["has_more"] is (len(expected) > 3), route
        assert payload["page"] == {"limit": 2, "offset": 1}, route

        first = client.get(route, params={"project_id": "alpha", "limit": 2, "offset": 0})
        assert first.json()["has_more"] is (len(expected) > 2), route
        assert [row["id"] for row in first.json()[key]] == [row["id"] for row in expected[:2]], route


def test_story_entity_search_can_include_archived_counterpart_candidates(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    active = client.post(
        "/api/story/entities", json={"kind": "character", "name": "仍在活动的人物"}
    ).json()
    archived = client.post(
        "/api/story/entities", json={"kind": "character", "name": "已归档人物"}
    ).json()
    changed = client.patch(
        f"/api/story/entities/{archived['id']}",
        json={"status": "archived", "expected_revision_id": archived["revision_id"]},
    )
    assert changed.status_code == 200

    all_candidates = client.get("/api/story/entities", params={"status": "all", "limit": 50})
    active_candidates = client.get("/api/story/entities", params={"status": "active", "limit": 50})

    assert all_candidates.status_code == 200
    assert {row["id"] for row in all_candidates.json()["entities"]} >= {active["id"], archived["id"]}
    assert archived["id"] not in {row["id"] for row in active_candidates.json()["entities"]}


def test_story_entity_fields_and_search_respect_the_frozen_text_limits(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)

    long_name = client.post(
        "/api/story/entities", json={"kind": "term", "name": "名" * 161}
    )
    long_summary = client.post(
        "/api/story/entities", json={"kind": "term", "name": "规则", "summary": "说明" * 10001}
    )
    long_query = client.get("/api/story/entities", params={"q": "查" * 501})

    assert long_name.status_code == 400
    assert long_summary.status_code == 400
    assert long_query.status_code == 400

    created = client.post(
        "/api/story/entities", json={"kind": "term", "name": "旧名", "summary": "旧说明"}
    ).json()
    rejected_update = client.patch(
        f"/api/story/entities/{created['id']}",
        json={"name": "新" * 161, "expected_revision_id": created["revision_id"]},
    )
    assert rejected_update.status_code == 400
    assert client.get(f"/api/story/entities/{created['id']}").json()["name"] == "旧名"


def test_non_person_entity_kinds_round_trip_in_their_shared_story_record_owner(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post(
        "/api/story/projects", json={"project_id": "alpha", "name": "Alpha"}
    ).status_code == 200
    examples = (
        ("organization", "组织", "组织宗旨：互通航道。", "组织宗旨：保护夜航者。"),
        ("world_rule", "潮汐契约", "适用范围：旧港。限制：退潮时。例外：灯塔熄灭。", "适用范围：整座海湾。限制：日出前。例外：作者明确豁免。"),
        ("object", "雾笛", "用途：雾夜引航。归属：港务会。", "用途：雾夜引航。归属：守塔人。"),
        ("term", "回声税", "含义：航线通行费。适用范围：内湾。", "含义：以记忆缴纳的通行费。适用范围：旧航道。"),
    )

    for kind, name, summary, updated_summary in examples:
        created = client.post(
            "/api/story/entities?project_id=alpha",
            json={"kind": kind, "name": name, "summary": summary},
        )
        assert created.status_code == 200
        row = created.json()
        assert row["kind"] == kind
        assert row["summary"] == summary
        assert row["document_sync"]["path"]
        assert "summary" not in row["metadata"]

        updated = client.patch(
            f"/api/story/entities/{row['id']}?project_id=alpha",
            json={
                "summary": updated_summary,
                "expected_revision_id": row["revision_id"],
                "expected_updated_at": row["updated_at"],
            },
        )
        assert updated.status_code == 200
        assert updated.json()["kind"] == kind
        assert updated.json()["summary"] == updated_summary
        assert updated.json()["document_sync"]["path"] == row["document_sync"]["path"]
        assert "summary" not in updated.json()["metadata"]
        assert client.get(f"/api/story/entities/{row['id']}?project_id=alpha").json()["summary"] == updated_summary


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


def test_project_overview_reports_counts_and_blueprint_state(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post(
        "/api/story/projects", json={"project_id": "alpha", "name": "Alpha"}
    ).status_code == 200
    chapter = client.post(
        "/api/story/chapters?project_id=alpha",
        json={"title": "第一章", "note_path": "1.md", "operation_id": "op_ch1", "status": "planned", "content": ""},
    )
    assert chapter.status_code == 200, chapter.text
    luna = client.post(
        "/api/story/entities?project_id=alpha", json={"kind": "character", "name": "Luna"}
    ).json()
    archive = client.post(
        "/api/story/entities?project_id=alpha", json={"kind": "organization", "name": "Archive"}
    ).json()
    assert client.post(
        "/api/story/relationships?project_id=alpha",
        json={"source_entity_id": luna["id"], "target_entity_id": archive["id"], "relation_type": "hostile_to"},
    ).status_code == 200
    assert client.post(
        "/api/story/facts?project_id=alpha",
        json={"subject_entity_id": luna["id"], "predicate": "holds", "object_value": "map"},
    ).status_code == 200
    assert client.post(
        "/api/story/threads?project_id=alpha", json={"title": "线索"}
    ).status_code == 200

    overview = client.get("/api/story/project?project_id=alpha").json()

    assert overview["counts"]["chapters"] == 1
    assert overview["counts"]["entities"] == 2
    assert overview["counts"]["relationships"] == 1
    assert overview["counts"]["facts"] == 1
    assert overview["counts"]["threads"] == 1
    assert overview["blueprint"]["book_adopted"] is False
    assert overview["created_at"] and overview["updated_at"]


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

    oversized_stage = client.post(
        f"/api/story/narrative-runs/{run.json()['id']}/stage-draft",
        json={"title": "过大候选", "content": "大" * 180_000},
    )
    assert oversized_stage.status_code == 413
    assert oversized_stage.json()["detail"]["code"] == "request_too_large"
    assert client.get("/api/story/draft-candidates", params={"chapter_id": chapter["id"]}).json()["candidates"] == []

    staged = client.post(
        f"/api/story/narrative-runs/{run.json()['id']}/stage-draft",
        json={"title": "第一章候选", "content": "灯塔从雾里露出轮廓。"},
    )
    assert staged.status_code == 200
    candidate = staged.json()
    candidate_path = f"/api/story/draft-candidates/{candidate['id']}"
    original_hash = hashlib.sha256(candidate["content"].encode("utf-8")).hexdigest()
    oversized_edit = client.patch(
        candidate_path,
        json={
            "content": "中" * (512 * 1024),
            "expected_content_hash": original_hash,
            "expected_revision_id": chapter["current_revision_id"],
        },
    )
    assert oversized_edit.status_code == 413
    assert client.get(candidate_path).json()["content"] == candidate["content"]

    oversized_extra_field = client.patch(
        candidate_path,
        json={
            "content": candidate["content"],
            "expected_content_hash": original_hash,
            "expected_revision_id": chapter["current_revision_id"],
            "unused": "x" * (512 * 1024),
        },
    )
    assert oversized_extra_field.status_code == 413
    assert client.get(candidate_path).json()["content"] == candidate["content"]

    saved_same_body = client.patch(
        candidate_path,
        json={
            "content": candidate["content"],
            "expected_content_hash": original_hash,
            "expected_revision_id": chapter["current_revision_id"],
        },
    )
    assert saved_same_body.status_code == 200
    assert saved_same_body.json()["has_working_copy"] is True
    assert client.get(candidate_path).json()["has_working_copy"] is True

    stale_edit = client.patch(
        candidate_path,
        json={
            "content": "过期标签页的内容",
            "expected_content_hash": "0" * 64,
            "expected_revision_id": chapter["current_revision_id"],
        },
    )
    assert stale_edit.status_code == 409
    assert client.get(candidate_path).json()["content"] == candidate["content"]

    mixed_content = "灯塔从雾里露出轮廓。\n\n作者补上的尾声。"
    edited = client.patch(
        candidate_path,
        json={
            "content": mixed_content,
            "expected_content_hash": original_hash,
            "expected_revision_id": chapter["current_revision_id"],
        },
    )
    assert edited.status_code == 200
    assert "content" not in edited.json()
    candidate = client.get(candidate_path).json()
    assert candidate["content"] == mixed_content
    assert candidate["content_hash"] == hashlib.sha256(mixed_content.encode("utf-8")).hexdigest()

    missing_apply_receipt = client.post(f"{candidate_path}/apply", json={
        "expected_revision_id": chapter["current_revision_id"],
    })
    assert missing_apply_receipt.status_code == 400
    stale_apply = client.post(
        f"{candidate_path}/apply",
        json={
            "expected_revision_id": chapter["current_revision_id"],
            "expected_candidate_hash": original_hash,
        },
    )
    assert stale_apply.status_code == 409
    assert client.get(f"/api/story/chapters/{chapter['id']}").json()["current_revision_id"] == chapter[
        "current_revision_id"
    ]

    applied = client.post(
        f"{candidate_path}/apply",
        json={
            "expected_revision_id": chapter["current_revision_id"],
            "expected_candidate_hash": candidate["content_hash"],
        },
    )
    assert applied.status_code == 200
    assert applied.json()["draft"]["status"] == "applied"
    assert applied.json()["chapter"]["current_revision_id"] != chapter["current_revision_id"]
    assert client.get(f"/api/story/chapters/{chapter['id']}").json()["content"] == mixed_content

    delivery = client.post("/api/story/deliveries", json={"format": "markdown", "title": "雾中灯塔"})
    assert delivery.status_code == 200, delivery.text
    assert delivery.json()["status"] == "generated"
    assert delivery.json()["chapter_order"] == ["01.md"]
    assert delivery.json()["manifest"]["revisions"][chapter["id"]]
    downloaded = client.get(f"/api/story/deliveries/{delivery.json()['id']}/download")
    assert downloaded.status_code == 200
    assert "第一章" in downloaded.text


def test_oversized_draft_candidate_detail_is_rejected_without_truncating_saved_text(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "长候选.md", "title": "长候选", "content": "开头。"},
    ).json()
    card_set = client.post(
        "/api/story/card-sets", json={"chapter_id": chapter["id"], "seed": 13, "count": 1}
    ).json()
    card = card_set["cards"][0]
    selected = client.post(
        f"/api/story/card-sets/{card_set['card_set']['id']}/select", json={"card_id": card["id"]}
    )
    assert selected.status_code == 200
    run = client.post(
        "/api/story/narrative-runs",
        json={
            "chapter_id": chapter["id"],
            "kind": "draft",
            "card_set_id": card_set["card_set"]["id"],
            "selected_card_id": card["id"],
            "author_instruction": "保持原文。",
        },
    )
    assert run.status_code == 200
    content = "长候选正文" * 100_000
    candidate = main.get_story_narrative(None).stage_draft_candidate(run.json()["id"], content=content)

    response = client.get(f"/api/story/draft-candidates/{candidate['id']}")

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "response_too_large"
    assert "长候选正文".encode("utf-8") not in response.content
    assert main.get_story_narrative(None).get_candidate(candidate["id"])["content"] == content


def test_story_api_returns_latest_review_report_projection_and_empty_state(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()

    response = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    )

    assert response.status_code == 200
    assert response.json() == {
        "run": None,
        "chapter": {"id": chapter["id"], "title": "第一章"},
        "source_path": None,
        # B11：报告要说清「神的是什么」；空态四项都为 None，而不是缺键。
        "source_kind": None,
        "source_id": None,
        "source_hash": None,
        "base_revision_id": None,
        "goal_report": None,
        "findings": [],
        "report_fingerprint": None,
    }


def _seed_succeeded_review_run(chapter, *, context_manifest=None):
    import uuid

    from backend.story_review import ReviewService

    narrative = main.get_story_narrative()
    store = main.get_story_store()
    adapter = main.get_chapter_adapter()
    source = adapter.get(chapter["id"])
    context = context_manifest
    if context is None:
        context = main.build_story_narrative_context(
            None,
            {"scene": "continuity_review", "scope": "author", "max_chars": 8_000},
            chapter["id"],
        )
    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="review",
        context_manifest=context,
        idempotency_key=f"review-fixture:{uuid.uuid4().hex}",
    )
    snapshot = run["input"]["chapter_goal_snapshot"]
    review = ReviewService(store, notes_root=main.get_project_notes_dir())
    goal_report = review.validate_chapter_goal_results(snapshot, [], body=source["content"])
    jobs = main.get_story_jobs()
    _job, lease_token = jobs.claim(worker_id="review-fixture", job_id=run["job_id"])
    finished = jobs.finish(
        run["job_id"],
        lease_token,
        result={
            "task": "review",
            "output": {
                "findings": [
                    {"rule_id": "pacing", "severity": "warning", "message": "节奏偏快。", "source": {}}
                ],
                "goal_report": goal_report,
            },
            "text": "test provider output",
        },
    )
    return narrative.sync_run(run["id"], job=finished)


def _confirm_review_revision(client, chapter, report_run, *, idempotency_key):
    projection = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    ).json()
    response = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={
            "idempotency_key": idempotency_key,
            "report_fingerprint": projection["report_fingerprint"],
            "selections": [{"key": "finding:0:pacing", "note": "调整节奏。"}],
            "author_instruction": "保持第一人称。",
        },
    )
    assert response.status_code == 200
    return main.get_story_narrative().get_run(response.json()["id"])


def test_story_api_confirms_review_snapshot_and_retries_idempotently(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    projection = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    ).json()
    payload = {
        "idempotency_key": "m04c-confirm-001",
        "report_fingerprint": projection["report_fingerprint"],
        "selections": [{"key": "finding:0:pacing", "note": "让转折更有停顿。"}],
        "author_instruction": "保留第一人称。",
    }

    confirmed = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json=payload,
    )

    assert confirmed.status_code == 200
    confirmation = confirmed.json()
    assert len(confirmed.content) <= 512 * 1024
    assert set(confirmation) == {"id", "status", "created_at", "updated_at", "error_code"}
    run = main.get_story_narrative().get_run(confirmation["id"])
    frozen = run["input"]["chapter_review_snapshot"]
    assert run["kind"] == "draft"
    assert frozen["report_run_id"] == report_run["id"]
    assert frozen["report_fingerprint"] == projection["report_fingerprint"]
    assert frozen["chapter_revision_id"] == chapter["current_revision_id"]
    assert frozen["source_body"] == "雾从河面升起。"
    assert frozen["selected_items"][0]["note"] == "让转折更有停顿。"
    assert run["job"]["status"] == "queued"

    newer_report_run = _seed_succeeded_review_run(chapter)
    latest_projection = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    ).json()
    assert newer_report_run["id"] != report_run["id"]
    assert latest_projection["run"]["id"] == newer_report_run["id"]

    retried = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json=payload,
    )
    assert retried.status_code == 200
    assert retried.json()["id"] == run["id"]

    mismatched_retry = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={**payload, "selections": [{"key": "finding:0:pacing", "note": "改成不同要求。"}]},
    )
    assert mismatched_retry.status_code == 409
    assert mismatched_retry.json()["detail"]["code"] == "narrative_idempotency_conflict"
    matching = [
        item for item in main.get_story_narrative().list_runs(chapter_id=chapter["id"])
        if (item.get("input") or {}).get("chapter_review_snapshot", {}).get("report_run_id") == report_run["id"]
    ]
    assert len(matching) == 1


def test_story_api_confirmation_returns_bounded_run_projection(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾" * 100_000, "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter, context_manifest={})
    projection = client.get(
        "/api/story/narrative-runs/latest-review", params={"chapter_id": chapter["id"]}
    ).json()

    response = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={
            "idempotency_key": "m04c-bounded-confirmation",
            "report_fingerprint": projection["report_fingerprint"],
            "selections": [{"key": "finding:0:pacing", "note": "调整节奏。"}],
            "author_instruction": "",
        },
    )

    assert response.status_code == 200
    assert len(response.content) <= 512 * 1024
    payload = response.json()
    assert payload == {
        "id": payload["id"],
        "status": "queued",
        "created_at": response.json()["created_at"],
        "updated_at": response.json()["updated_at"],
        "error_code": None,
    }


def test_story_api_refuses_empty_review_revision_selection_without_enqueuing(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    projection = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    ).json()
    before_runs = main.get_story_narrative().list_runs(chapter_id=chapter["id"])

    response = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={
            "idempotency_key": "m04c-empty-selection",
            "report_fingerprint": projection["report_fingerprint"],
            "selections": [],
            "author_instruction": "",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "review_selection_required"
    after_runs = main.get_story_narrative().list_runs(chapter_id=chapter["id"])
    assert len(after_runs) == len(before_runs)


def test_story_api_rejects_oversized_review_revision_choices_without_enqueuing(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    projection = client.get(
        "/api/story/narrative-runs/latest-review", params={"chapter_id": chapter["id"]}
    ).json()
    before = main.get_story_narrative().list_runs(chapter_id=chapter["id"])

    too_many = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={
            "idempotency_key": "m04c-too-many-items",
            "report_fingerprint": projection["report_fingerprint"],
            "selections": [{"key": f"goal:g{index}", "note": ""} for index in range(33)],
            "author_instruction": "",
        },
    )
    too_much_text = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={
            "idempotency_key": "m04c-too-much-text",
            "report_fingerprint": projection["report_fingerprint"],
            "selections": [{"key": "finding:0:pacing", "note": "改写" * 10_001}],
            "author_instruction": "",
        },
    )

    assert too_many.status_code == 400
    assert too_many.json()["detail"]["code"] == "payload_too_large"
    assert too_much_text.status_code == 400
    assert too_much_text.json()["detail"]["code"] == "invalid_payload"
    assert main.get_story_narrative().list_runs(chapter_id=chapter["id"]) == before


def test_story_api_refuses_confirmation_when_the_chapter_source_is_stale(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    projection = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    ).json()
    adapter = main.get_chapter_adapter()
    current = main.get_story_store().get_chapter(chapter["id"])
    adapter.update(
        chapter["id"],
        expected_revision_id=current["current_revision_id"],
        expected_content_fingerprint=current["content_hash"],
        content="章节正文已改变。",
        content_supplied=True,
    )

    response = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={
            "idempotency_key": "m04c-stale-source",
            "report_fingerprint": projection["report_fingerprint"],
            "selections": [{"key": "finding:0:pacing", "note": "调整节奏。"}],
            "author_instruction": "",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "context_preview_stale"
    assert not [
        item for item in main.get_story_narrative().list_runs(chapter_id=chapter["id"])
        if (item.get("input") or {}).get("chapter_review_snapshot")
    ]


def test_story_api_rejects_a_report_replaced_before_confirmation(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    old_report = _seed_succeeded_review_run(chapter)
    old_projection = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    ).json()
    _seed_succeeded_review_run(chapter)

    response = client.post(
        f"/api/story/narrative-runs/{old_report['id']}/revise",
        json={
            "idempotency_key": "m04c-replaced-report",
            "report_fingerprint": old_projection["report_fingerprint"],
            "selections": [{"key": "finding:0:pacing", "note": "调整节奏。"}],
            "author_instruction": "",
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "context_preview_stale"


def test_story_api_stages_review_revision_candidate_once_from_generated_output(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    projection = client.get(
        "/api/story/narrative-runs/latest-review",
        params={"chapter_id": chapter["id"]},
    ).json()
    confirmed = client.post(
        f"/api/story/narrative-runs/{report_run['id']}/revise",
        json={
            "idempotency_key": "m04c-stage-once",
            "report_fingerprint": projection["report_fingerprint"],
            "selections": [{"key": "finding:0:pacing", "note": "调整节奏。"}],
            "author_instruction": "",
        },
    )
    assert confirmed.status_code == 200
    run = main.get_story_narrative().get_run(confirmed.json()["id"])
    jobs = main.get_story_jobs()
    _job, lease_token = jobs.claim(worker_id="revision-fixture", job_id=run["job_id"])
    finished = jobs.finish(
        run["job_id"],
        lease_token,
        result={"task": "draft", "output": "模型修订候选正文。", "text": "模型修订候选正文。"},
    )
    main.get_story_narrative().sync_run(run["id"], job=finished)

    overridden = client.post(
        f"/api/story/narrative-runs/{run['id']}/stage-draft",
        json={"content": "客户端伪造的候选正文。"},
    )
    assert overridden.status_code == 400
    assert overridden.json()["detail"]["code"] == "review_revision_output_mismatch"
    assert main.get_story_narrative().list_candidates(chapter_id=chapter["id"]) == []

    first = client.post(f"/api/story/narrative-runs/{run['id']}/stage-draft", json={})
    second = client.post(f"/api/story/narrative-runs/{run['id']}/stage-draft", json={})

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert first.json()["content"] == "模型修订候选正文。"
    assert first.json()["narrative_run_id"] == run["id"]


def test_story_api_restores_review_revision_state_and_candidate_after_refresh(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    run = _confirm_review_revision(client, chapter, report_run, idempotency_key="m04c-status-recovery")

    pending = client.get(f"/api/story/narrative-runs/{report_run['id']}/revision")

    assert pending.status_code == 200
    assert pending.json()["report_run_id"] == report_run["id"]
    assert pending.json()["revision_run"] == {
        "id": run["id"],
        "status": "queued",
        "created_at": run["created_at"],
        "updated_at": run["updated_at"],
        "error_code": None,
    }
    assert pending.json()["candidate"] is None

    jobs = main.get_story_jobs()
    _job, lease_token = jobs.claim(worker_id="revision-recovery-fixture", job_id=run["job_id"])
    finished = jobs.finish(
        run["job_id"],
        lease_token,
        result={"task": "draft", "output": "模型修订候选正文。", "text": "模型修订候选正文。"},
    )
    main.get_story_narrative().sync_run(run["id"], job=finished)
    candidate = client.post(f"/api/story/narrative-runs/{run['id']}/stage-draft", json={}).json()

    restored = client.get(f"/api/story/narrative-runs/{report_run['id']}/revision")
    assert restored.status_code == 200
    assert restored.json()["revision_run"]["status"] == "succeeded"
    assert restored.json()["candidate"] == {
        "id": candidate["id"],
        "title": candidate["title"],
        "status": "staged",
        "created_at": candidate["created_at"],
        "updated_at": candidate["updated_at"],
        "source_review": candidate["source_review"],
    }
    assert "content" not in restored.json()["candidate"]

    assert client.post("/api/story/projects", json={"project_id": "beta", "name": "Beta"}).status_code == 200
    cross_project = client.get(
        f"/api/story/narrative-runs/{report_run['id']}/revision?project_id=beta"
    )
    assert cross_project.status_code == 404


def test_story_api_never_stages_cancelled_or_unknown_review_revisions(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    jobs = main.get_story_jobs()
    narrative = main.get_story_narrative()

    canceled_chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    canceled_report = _seed_succeeded_review_run(canceled_chapter)
    canceled_run = _confirm_review_revision(
        client, canceled_chapter, canceled_report, idempotency_key="m04c-canceled-no-candidate"
    )
    assert jobs.cancel(canceled_run["job_id"])["status"] == "canceled"
    canceled_state = client.get(
        f"/api/story/narrative-runs/{canceled_report['id']}/revision"
    )
    assert canceled_state.status_code == 200
    assert canceled_state.json()["revision_run"]["status"] == "canceled"
    canceled_stage = client.post(f"/api/story/narrative-runs/{canceled_run['id']}/stage-draft", json={})
    assert canceled_stage.status_code == 400
    assert narrative.list_candidates(chapter_id=canceled_chapter["id"]) == []

    unknown_chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "02.md", "title": "第二章", "content": "雨落在石阶。", "status": "drafting"},
    ).json()
    unknown_report = _seed_succeeded_review_run(unknown_chapter)
    unknown_run = _confirm_review_revision(
        client, unknown_chapter, unknown_report, idempotency_key="m04c-unknown-no-candidate"
    )
    _job, lease_token = jobs.claim(worker_id="revision-unknown-fixture", job_id=unknown_run["job_id"])
    finished = jobs.finish(
        unknown_run["job_id"], lease_token,
        status="outcome_unknown", error={"code": "outcome_unknown", "message": "provider outcome unavailable"},
    )
    narrative.sync_run(unknown_run["id"], job=finished)
    unknown_state = client.get(
        f"/api/story/narrative-runs/{unknown_report['id']}/revision"
    )
    assert unknown_state.status_code == 200
    assert unknown_state.json()["revision_run"]["status"] == "outcome_unknown"
    unknown_stage = client.post(f"/api/story/narrative-runs/{unknown_run['id']}/stage-draft", json={})
    assert unknown_stage.status_code == 400
    assert narrative.list_candidates(chapter_id=unknown_chapter["id"]) == []


def test_story_revision_worker_blocks_provider_when_confirmed_source_has_changed(monkeypatch, tmp_path):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    store = main.get_story_store()
    update_model_settings(store, provider="fake", model="m04c-stale-before-provider")
    run = _confirm_review_revision(client, chapter, report_run, idempotency_key="m04c-worker-stale")
    adapter = main.get_chapter_adapter()
    current = store.get_chapter(chapter["id"])
    adapter.update(
        chapter["id"],
        expected_revision_id=current["current_revision_id"],
        expected_content_fingerprint=current["content_hash"],
        content="确认以后作者又改了正文。",
        content_supplied=True,
    )
    provider_calls = []
    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda *_args, **_kwargs: provider_calls.append(True) or FakeProvider("不应被请求"),
    )

    result = StoryJobWorker(store, notes_root=main.get_project_notes_dir()).run_once(run["job_id"])

    assert result["status"] == "failed"
    assert result["error"]["code"] == "context_preview_stale"
    assert provider_calls == []
    assert main.get_story_narrative().list_candidates(chapter_id=chapter["id"]) == []


def test_story_revision_worker_keeps_the_confirmed_report_after_a_newer_review(monkeypatch, tmp_path):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    store = main.get_story_store()
    update_model_settings(store, provider="fake", model="m04c-report-immutability")
    run = _confirm_review_revision(client, chapter, report_run, idempotency_key="m04c-report-immutability")
    newer_report = _seed_succeeded_review_run(chapter)
    assert newer_report["id"] != report_run["id"]

    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda *_args, **_kwargs: FakeProvider("沿用确认时的报告，生成可审阅修稿。"),
    )
    finished = StoryJobWorker(store, notes_root=main.get_project_notes_dir()).run_once(run["job_id"])

    assert finished["status"] == "succeeded"
    synced = main.get_story_narrative().get_run(run["id"])
    assert synced["input"]["chapter_review_snapshot"]["report_run_id"] == report_run["id"]
    candidate = client.post(f"/api/story/narrative-runs/{run['id']}/stage-draft", json={}).json()
    assert candidate["source_review"]["run_id"] == report_run["id"]
    assert candidate["source_review"]["report_fingerprint"] == synced["input"]["chapter_review_snapshot"]["report_fingerprint"]


def test_story_revision_worker_discards_output_if_source_changes_during_generation(monkeypatch, tmp_path):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker
    from backend.story_documents import content_fingerprint

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    store = main.get_story_store()
    adapter = main.get_chapter_adapter()
    update_model_settings(store, provider="fake", model="m04c-stale-during-provider")
    run = _confirm_review_revision(client, chapter, report_run, idempotency_key="m04c-worker-race")

    def change_source_during_generation(_request):
        current = store.get_chapter(chapter["id"])
        current_content = adapter.get(chapter["id"])["content"]
        adapter.update(
            chapter["id"],
            expected_revision_id=current["current_revision_id"],
            expected_content_fingerprint=content_fingerprint(current_content),
            content="正文在修稿生成期间再次变化。",
            content_supplied=True,
        )
        return "不应成为成功候选的旧版本修稿。"

    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda *_args, **_kwargs: FakeProvider(change_source_during_generation),
    )

    result = StoryJobWorker(store, notes_root=main.get_project_notes_dir()).run_once(run["job_id"])

    assert result["status"] == "failed"
    assert result["error"]["code"] == "context_preview_stale"
    assert result["result"] is None
    assert main.get_story_narrative().list_candidates(chapter_id=chapter["id"]) == []


def test_story_revision_worker_does_not_publish_a_late_result_after_cancel(monkeypatch, tmp_path):
    from backend import story_job_worker
    from backend.ai import FakeProvider, update_model_settings
    from backend.story_job_worker import StoryJobWorker

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。", "status": "drafting"},
    ).json()
    report_run = _seed_succeeded_review_run(chapter)
    store = main.get_story_store()
    update_model_settings(store, provider="fake", model="m04c-cancel-late-result")
    run = _confirm_review_revision(client, chapter, report_run, idempotency_key="m04c-cancel-late-result")

    def cancel_then_return(_request):
        main.get_story_jobs().cancel(run["job_id"])
        return "迟到的修稿正文不得落入成功结果。"

    monkeypatch.setattr(
        story_job_worker,
        "provider_for",
        lambda *_args, **_kwargs: FakeProvider(cancel_then_return),
    )

    result = StoryJobWorker(store, notes_root=main.get_project_notes_dir()).run_once(run["job_id"])

    assert result["status"] == "canceled"
    assert result["result"] is None
    assert main.get_story_narrative().get_run(run["id"])["status"] == "canceled"
    assert main.get_story_narrative().list_candidates(chapter_id=chapter["id"]) == []


def test_story_api_rejects_narrative_run_when_context_sources_changed_after_preview(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾从河面升起。" * 40, "status": "drafting"},
    ).json()
    context = main.build_story_narrative_context(
        None,
        {"scene": "chapter_generation", "scope": "author", "query": "河面"},
        chapter["id"],
    )
    (tmp_path / "01.md").write_text("正文已在预览后发生变化。" * 40, encoding="utf-8")

    response = client.post(
        "/api/story/narrative-runs",
        json={"chapter_id": chapter["id"], "kind": "draft", "context_manifest": context},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "context_preview_stale"


def test_story_api_blocks_narrative_run_when_required_context_exceeds_budget(monkeypatch, tmp_path):
    from backend.context_builder import build_context

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "雾。" * 2_000, "status": "drafting"},
    ).json()
    context = build_context(
        str(tmp_path),
        main.get_story_store(),
        scene="chapter_generation",
        chapter_id=chapter["id"],
        query="雾",
        scope="author",
        max_chars=128,
    )
    assert any(
        str(gap.get("kind") or "").startswith("required_")
        for gap in context["coverage_gaps"]
    ), context["coverage_gaps"]

    response = client.post(
        "/api/story/narrative-runs",
        json={"chapter_id": chapter["id"], "kind": "draft", "context_manifest": context},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "context_required_budget"


def test_story_api_revalidates_narrative_sources_again_before_worker_send(monkeypatch, tmp_path):
    from backend import story_job_worker

    provider_calls = []

    class ProviderMustNotRun:
        def generate(self, request):
            provider_calls.append(request)
            raise AssertionError("stale narrative context must be rejected before provider send")

    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store, **_kwargs: ProviderMustNotRun())
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    chapter = client.post(
        "/api/story/chapters",
        json={"note_path": "01.md", "title": "第一章", "content": "潮汐表锁在灯塔柜中。" * 30, "status": "drafting"},
    ).json()
    queued = client.post(
        "/api/story/narrative-runs",
        json={"chapter_id": chapter["id"], "kind": "draft"},
    )
    assert queued.status_code == 200 and queued.json()["status"] == "queued"
    (tmp_path / "01.md").write_text("作者已在排队后修改正文。" * 30, encoding="utf-8")

    result = client.post(f"/api/story/narrative-runs/{queued.json()['id']}/run", json={})

    assert result.status_code == 200
    assert result.json()["status"] == "stale"
    assert result.json()["error"]["code"] == "context_preview_stale"
    assert result.json()["job"]["error"]["code"] == "context_preview_stale"
    assert provider_calls == []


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
        lambda _store, **_kwargs: FakeProvider(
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
    monkeypatch.setattr(story_job_worker, "provider_for", lambda _store, **_kwargs: FakeProvider('{"candidates":[]}'))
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
    reopened = client.get("/api/share/alpha.md?project_id=alpha")
    assert reopened.json()["url"] == shared.json()["url"]
    served = client.get(f"/share/{token}?project_id=alpha")
    assert served.status_code == 200
    # 服务出去的页面只引用本机资源：运行时不向 CDN 伸手。
    assert "/static/vendor/marked/marked.min.js" in served.text
    assert "cdn.jsdelivr.net" not in served.text
    assert client.get(f"/share/{token}").status_code == 404
