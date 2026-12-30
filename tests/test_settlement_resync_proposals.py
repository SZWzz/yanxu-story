"""WP-04: settlement resync -> staged canon proposals (never silent canon writes)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_continuity_service import ChapterSettlementService, SettlementError
from backend.story_engine_changes import SCHEMA_VERSION, StoryEngineChangeService
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore


def _store(tmp_path: Path, project_id: str = "alpha") -> StoryStateStore:
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    return store


def _chapter(store: StoryStateStore, tmp_path: Path, idx: int = 1) -> dict:
    note_path = f"chapters/{idx:02d}.md"
    target = tmp_path / note_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"# 第{idx}章\n\n正文。\n", encoding="utf-8")
    return store.create_chapter(note_path=note_path, title=f"第{idx}章", status="drafting")


def _setup_client(monkeypatch, tmp_path: Path, project_id: str = "resync-proj"):
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(vault))
    monkeypatch.setitem(main.config["authentication"], "enabled", False)
    if "identity" in main.config:
        monkeypatch.setitem(main.config["identity"], "url", "")
    client = TestClient(main.app)
    res = client.post("/api/story/projects", json={"project_id": project_id, "name": "同步测试"})
    assert res.status_code in (200, 201), res.text
    return client, vault


def _invoke_tool(name: str, context: AgentToolContext, args: dict):
    registry = build_story_tool_registry()
    tool = registry.get(name)
    assert tool is not None, f"tool {name} not registered"
    result = tool.handler(context, tool.args_model(**args))
    return asyncio.run(result) if asyncio.iscoroutine(result) else result


def test_fresh_settlement_generates_staged_proposal_without_touching_canon(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    hero = store.create_entity(kind="character", name="林夜")
    thread = store.create_thread(title="渡口暗号", status="open")
    service = ChapterSettlementService(store, notes_root=tmp_path)
    settlement = service.save_author_settlement(
        chapter["id"],
        {
            "actual_exit_state": {"location": "渡口"},
            "new_facts": ["林夜看见船底刻着半枚印信"],
            "resolved_threads": ["渡口暗号"],
        },
    )
    before_commits = store.list_commits()
    before_facts = store.list_facts()
    before_thread = store.get_thread(thread["id"])

    result = service.propose_canon_updates_from_settlement(chapter["id"])

    assert result["settlement_id"] == settlement["id"]
    assert result["unmatched_items"] == []
    proposal = result["proposal"]
    assert proposal is not None
    assert proposal["kind"] == "story_changeset"
    assert proposal["status"] == "pending"
    stored = store.get_proposal(proposal["proposal_id"])
    assert stored is not None
    assert stored["actor"] == "continuity:settlement_resync"
    assert stored["payload"]["intent_category"] == "candidate"
    actions = stored["payload"]["actions"]
    assert [action["type"] for action in actions] == ["record_fact", "update_thread_status"]
    assert actions[0]["subject_entity_id"] == hero["id"]
    assert "渡口暗号" in actions[0]["object_value"] or "半枚印信" in actions[0]["object_value"]
    assert actions[1]["thread_id"] == thread["id"]
    assert actions[1]["status"] == "resolved"

    # Canon, threads and commits remain untouched until the author adopts.
    assert store.list_commits() == before_commits
    assert store.list_facts() == before_facts
    assert store.get_thread(thread["id"])["status"] == before_thread["status"] == "open"

    # Author adoption through the existing review path applies both actions in one commit.
    adopted = ReviewService(store, notes_root=tmp_path).commit_agent_proposal(
        proposal_id=proposal["proposal_id"],
        message="采用结算同步提案",
        author="author",
    )
    assert adopted["proposal"]["status"] == "committed"
    facts = store.list_facts()
    assert any(fact["subject_entity_id"] == hero["id"] for fact in facts)
    assert store.get_thread(thread["id"])["status"] == "resolved"
    assert len(store.list_commits()) == len(before_commits) + 1


def test_stale_settlement_is_rejected_with_conflict(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    store.create_entity(kind="character", name="林夜")
    service = ChapterSettlementService(store, notes_root=tmp_path)
    service.save_author_settlement(
        chapter["id"],
        {
            "actual_exit_state": {"location": "渡口"},
            "new_facts": ["林夜看见船底刻着半枚印信"],
        },
    )
    # Prose changed after the settlement -> effective settlement becomes stale.
    (tmp_path / chapter["note_path"]).write_text("# 第1章\n\n作者手改后的正文。\n", encoding="utf-8")
    stale = service.get_effective_settlement(chapter["id"])
    assert stale is not None and stale["freshness"]["state"] == "stale"

    with pytest.raises(SettlementError) as exc:
        service.propose_canon_updates_from_settlement(chapter["id"])
    assert exc.value.code == "settlement_stale"
    assert exc.value.http_status == 409
    assert "重新生成结算" in exc.value.message
    assert store.list_proposals() == []


def test_unmatched_items_are_reported_honestly_without_fabricated_ids(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    store.create_entity(kind="character", name="林夜")
    service = ChapterSettlementService(store, notes_root=tmp_path)
    service.save_author_settlement(
        chapter["id"],
        {
            "actual_exit_state": {},
            "new_facts": ["完全没人见过的神秘说法"],
            "resolved_threads": ["不存在的线索标题"],
        },
    )

    result = service.propose_canon_updates_from_settlement(chapter["id"])

    assert result["proposal"] is None
    assert result["settlement_id"]
    assert "未找到可直接映射的正典变更项" in result["message"]
    unmatched = result["unmatched_items"]
    assert len(unmatched) == 2
    kinds = {item["kind"] for item in unmatched}
    assert kinds == {"new_fact", "resolved_thread"}
    for item in unmatched:
        assert item["text"] in {"完全没人见过的神秘说法", "不存在的线索标题"}
        assert "entity_id" not in item
        assert "thread_id" not in item
    # No entity or thread ID is invented and no proposal is staged.
    assert store.list_proposals() == []
    assert store.list_facts() == []


def test_missing_settlement_raises_not_found(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    service = ChapterSettlementService(store, notes_root=tmp_path)
    with pytest.raises(SettlementError) as exc:
        service.propose_canon_updates_from_settlement(chapter["id"])
    assert exc.value.code == "settlement_not_found"
    assert exc.value.http_status == 404


def test_explicit_stale_settlement_id_is_rejected(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    store.create_entity(kind="character", name="林夜")
    service = ChapterSettlementService(store, notes_root=tmp_path)
    first = service.save_author_settlement(
        chapter["id"],
        {"actual_exit_state": {}, "new_facts": ["林夜看见半枚印信"]},
    )
    (tmp_path / chapter["note_path"]).write_text("# 第1章\n\n作者手改后的正文。\n", encoding="utf-8")
    fresh = service.save_author_settlement(
        chapter["id"],
        {"actual_exit_state": {}, "new_facts": ["林夜看见半枚印信"]},
    )
    # Explicitly choosing the old settlement is stale even though a fresh one exists.
    with pytest.raises(SettlementError) as exc:
        service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=first["id"])
    assert exc.value.code == "settlement_stale"
    ok = service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=fresh["id"])
    assert ok["proposal"] is not None


def test_http_settlement_propose_canon_route_and_project_isolation(monkeypatch, tmp_path):
    client, _vault = _setup_client(monkeypatch, tmp_path, project_id="resync-http")
    other = client.post("/api/story/projects", json={"project_id": "resync-other", "name": "另一个项目"})
    assert other.status_code in (200, 201), other.text
    chapter = client.post(
        "/api/story/chapters?project_id=resync-http",
        json={"note_path": "chapters/01.md", "title": "第一章", "content": "初版正文。"},
    ).json()
    client.post(
        "/api/story/entities?project_id=resync-http",
        json={"kind": "character", "name": "林夜"},
    ).raise_for_status()
    thread = client.post(
        "/api/story/threads?project_id=resync-http",
        json={"title": "渡口暗号"},
    ).json()
    saved = client.put(
        f"/api/story/chapters/{chapter['id']}/settlement?project_id=resync-http",
        json={
            "actual_exit_state": {"location": "渡口"},
            "new_facts": ["林夜看见船底刻着半枚印信"],
            "resolved_threads": ["渡口暗号"],
        },
    )
    assert saved.status_code == 200, saved.text

    openapi_paths = main.app.openapi()["paths"]
    assert "/api/story/chapters/{chapter_id}/settlement/propose-canon" in openapi_paths
    assert "post" in openapi_paths["/api/story/chapters/{chapter_id}/settlement/propose-canon"]

    proposed = client.post(
        f"/api/story/chapters/{chapter['id']}/settlement/propose-canon?project_id=resync-http",
        json={},
    )
    assert proposed.status_code == 200, proposed.text
    body = proposed.json()
    assert body["proposal"]["kind"] == "story_changeset"
    assert body["proposal"]["status"] == "pending"
    assert body["unmatched_items"] == []
    # Canon untouched and thread still open.
    threads = client.get("/api/story/threads?project_id=resync-http").json()["threads"]
    assert {item["id"]: item["status"] for item in threads}[thread["id"]] == "open"

    # Other project cannot read or propose using this chapter id.
    denied = client.post(
        f"/api/story/chapters/{chapter['id']}/settlement/propose-canon?project_id=resync-other",
        json={},
    )
    assert denied.status_code in (404, 400, 409)
    assert denied.status_code != 200

    # Stale settlement returns HTTP 409 with explicit code and message.
    client.patch(
        f"/api/story/chapters/{chapter['id']}?project_id=resync-http",
        json={"content": "手改后的正文。", "expected_revision_id": chapter["current_revision_id"]},
    ).raise_for_status()
    stale = client.post(
        f"/api/story/chapters/{chapter['id']}/settlement/propose-canon?project_id=resync-http",
        json={},
    )
    assert stale.status_code == 409, stale.text
    detail = stale.json()["detail"]
    assert detail["code"] == "settlement_stale"
    assert "重新生成结算" in detail["message"]


def test_agent_propose_canon_from_settlement_tool_is_project_and_chapter_scoped(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    other_chapter = _chapter(store, tmp_path, idx=2)
    store.create_entity(kind="character", name="林夜")
    service = ChapterSettlementService(store, notes_root=tmp_path)
    saved = service.save_author_settlement(
        chapter["id"], {"actual_exit_state": {}, "new_facts": ["林夜看见半枚印信"]}
    )
    registry = build_story_tool_registry()
    tool = registry.get("propose_canon_from_settlement")
    assert tool is not None
    assert tool.category == "story.propose"
    assert tool.side_effects == ("candidate_write",)
    assert tool.access == "propose"
    assert tool.requires_approval is False

    ctx = AgentToolContext(
        project_id="alpha",
        session_id="s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={"chapter_id": chapter["id"], "scope": "author"},
    )
    result = _invoke_tool("propose_canon_from_settlement", ctx, {})
    assert result["proposal"]["kind"] == "story_changeset"
    assert result["proposal"]["status"] == "pending"
    assert result["settlement_id"] == saved["id"]
    assert result["link"] == f"yanxu://version/proposals?proposal={result['proposal']['proposal_id']}"

    # Chapter scope boundary: another chapter is rejected from a bound session.
    with pytest.raises(ToolRejected):
        _invoke_tool("propose_canon_from_settlement", ctx, {"chapter_id": other_chapter["id"]})

    # Freshness failure is explicit and does not fabricate a pending proposal.
    (tmp_path / chapter["note_path"]).write_text("# 第1章\n\n手改。\n", encoding="utf-8")
    failed = _invoke_tool("propose_canon_from_settlement", ctx, {})
    assert failed["status"] == "failed"
    assert failed["error_code"] == "settlement_stale"


def test_record_fact_and_update_thread_status_actions_simulate_and_apply(tmp_path):
    store = _store(tmp_path)
    hero = store.create_entity(kind="character", name="林夜")
    thread = store.create_thread(title="渡口暗号", status="open")
    request = {
        "schema_version": SCHEMA_VERSION,
        "actions": [
            {
                "action_id": "fact-1",
                "type": "record_fact",
                "subject_entity_id": hero["id"],
                "predicate": "settlement_fact",
                "object_value": "林夜看见半枚印信",
            },
            {
                "action_id": "thread-1",
                "type": "update_thread_status",
                "thread_id": thread["id"],
                "status": "resolved",
            },
        ],
    }
    preview = StoryEngineChangeService(store).simulate(request)
    assert preview["status"] == "valid"
    assert [item["type"] for item in preview["actions"]] == ["record_fact", "update_thread_status"]
    assert preview["actions"][1]["before"]["status"] == "open"
    staged = StoryEngineChangeService(store).stage(
        request,
        idempotency_key="resync-actions",
        intent_category="candidate",
        actor="continuity:settlement_resync",
    )
    assert staged["status"] == "pending"
    assert store.list_facts() == []
    assert store.get_thread(thread["id"])["status"] == "open"

    ReviewService(store).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="采用", author="author"
    )
    facts = store.list_facts()
    assert len(facts) == 1
    assert facts[0]["subject_entity_id"] == hero["id"]
    assert facts[0]["object_value"] == "林夜看见半枚印信"
    assert store.get_thread(thread["id"])["status"] == "resolved"


def test_record_fact_without_predicate_and_uppercase_thread_status_normalize_cleanly(tmp_path):
    from backend.story_material_workflows import StoryMaterialWorkflowService

    store = _store(tmp_path)
    hero = store.create_entity(kind="character", name="林夜")
    thread = store.create_thread(title="渡口暗号", status="open")
    request = {
        "schema_version": SCHEMA_VERSION,
        "actions": [
            {
                "action_id": "fact-no-pred",
                "type": "record_fact",
                "subject_entity_id": hero["id"],
                "object_value": "林夜拾到铁牌",
            },
            {
                "action_id": "thread-upper",
                "type": "update_thread_status",
                "thread_id": thread["id"],
                "status": "  RESOLVED  ",
            },
        ],
    }
    service = StoryEngineChangeService(store)
    preview = service.simulate(request)
    assert preview["status"] == "valid"
    assert preview["normalized_actions"][0]["predicate"] == "fact"
    assert preview["normalized_actions"][1]["status"] == "resolved"

    staged = service.stage(
        request,
        idempotency_key="generic-fact-and-status",
        intent_category="candidate",
        actor="agent",
    )
    committed = ReviewService(store).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="采用", author="author"
    )
    facts = store.list_facts()
    assert len(facts) == 1
    assert facts[0]["predicate"] == "fact"
    assert facts[0]["source_stamp"] != "continuity:settlement_resync"
    assert "章节结算同步" not in (facts[0].get("notes") or "")
    assert store.get_thread(thread["id"])["status"] == "resolved"

    assert committed["commit"]["id"]
    verified = StoryMaterialWorkflowService(store)._verify_chapter_sync_readback(
        [{"phase": "stage", "candidate_proposal_ids": [staged["proposal_id"]]}]
    )
    assert verified["status"] == "verified"
    assert verified["action_count"] == 2


def test_settlement_resync_deduplicates_threads_and_handles_explicit_settlement_states(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    store.create_entity(kind="character", name="林夜")
    store.create_thread(title="渡口暗号", status="open")
    service = ChapterSettlementService(store, notes_root=tmp_path)

    # Duplicate thread titles in resolved_threads should not cause duplicate_field_write.
    saved = service.save_author_settlement(
        chapter["id"],
        {
            "actual_exit_state": {},
            "new_facts": ["林夜发现暗格"],
            "resolved_threads": ["渡口暗号", "渡口暗号"],
        },
    )
    res = service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=saved["id"])
    assert res["proposal"] is not None

    # Pending and failed explicit settlement IDs are rejected with 409 settlement_not_ready.
    pending_row = service.record_pending_settlement(chapter["id"])
    with pytest.raises(SettlementError) as pending_exc:
        service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=pending_row["id"])
    assert pending_exc.value.code == "settlement_not_ready"
    assert pending_exc.value.http_status == 409

    failed_row = service._record_failed(
        chapter_id=chapter["id"],
        chapter=store.get_chapter(chapter["id"]),
        rev_id=chapter["current_revision_id"],
        body_hash="",
        code="provider_timeout",
        message="timeout",
    )
    with pytest.raises(SettlementError) as failed_exc:
        service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=failed_row["id"])
    assert failed_exc.value.code == "settlement_not_ready"
    assert failed_exc.value.http_status == 409

    # Explicit settlement lookup works even when >200 newer settlement rows exist.
    for _ in range(205):
        service.record_pending_settlement(chapter["id"])
    old_ok = service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=saved["id"])
    assert old_ok["proposal"]["proposal_id"] == res["proposal"]["proposal_id"]


def test_settlement_resync_repropose_after_rejection_and_pov_scope(tmp_path):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    hero = store.create_entity(kind="character", name="林夜")
    secret_entity = store.create_entity(kind="character", name="幕后黑手")
    store.create_thread(title="公开线索", status="open")
    store.create_thread(title="秘密阴谋", status="open")
    service = ChapterSettlementService(store, notes_root=tmp_path)
    saved = service.save_author_settlement(
        chapter["id"],
        {
            "actual_exit_state": {},
            "new_facts": ["林夜推开铁门", "幕后黑手现身"],
            "resolved_threads": ["公开线索", "秘密阴谋"],
        },
    )

    first = service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=saved["id"])
    first_id = first["proposal"]["proposal_id"]
    # Retry while pending is idempotent.
    retry = service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=saved["id"])
    assert retry["proposal"]["proposal_id"] == first_id

    # Rejecting the first proposal allows re-proposing instead of failing with 409 conflict.
    with store._connect() as conn:
        conn.execute(
            "UPDATE proposals SET status = 'rejected' WHERE id = ? AND project_id = ?",
            (first_id, store.project_id),
        )
    second = service.propose_canon_updates_from_settlement(chapter["id"], settlement_id=saved["id"])
    second_id = second["proposal"]["proposal_id"]
    assert second_id != first_id
    assert second["proposal"]["status"] == "pending"

    # Explicit POV filter excludes hidden entities & threads from both proposal and unmatched leak.
    with store._connect() as conn:
        conn.execute(
            "UPDATE proposals SET status = 'rejected' WHERE id = ? AND project_id = ?",
            (second_id, store.project_id),
        )
    scoped = service.propose_canon_updates_from_settlement(
        chapter["id"],
        settlement_id=saved["id"],
        allowed_entity_ids={hero["id"]},
        allowed_thread_ids={store.list_threads()[0]["id"] if store.list_threads()[0]["title"] == "公开线索" else store.list_threads()[1]["id"]},
    )
    assert scoped["proposal"] is not None
    stored = store.get_proposal(scoped["proposal"]["proposal_id"])
    action_subjects = {
        a.get("subject_entity_id") for a in stored["payload"]["actions"] if a["type"] == "record_fact"
    }
    assert secret_entity["id"] not in action_subjects
    assert hero["id"] in action_subjects
    action_threads = {
        a.get("thread_id") for a in stored["payload"]["actions"] if a["type"] == "update_thread_status"
    }
    assert len(action_threads) == 1
    assert any(item["text"] == "幕后黑手现身" for item in scoped["unmatched_items"])
    assert any(item["text"] == "秘密阴谋" for item in scoped["unmatched_items"])


def test_agent_propose_canon_from_settlement_tool_respects_pov_scope(tmp_path, monkeypatch):
    store = _store(tmp_path)
    chapter = _chapter(store, tmp_path)
    pos = store.create_position(label="第1章", chapter_id=chapter["id"], ordinal=1.0)
    viewer = store.create_entity(kind="character", name="林夜")
    secret = store.create_entity(kind="character", name="暗影首领")
    secret_thread = store.create_thread(title="暗线计划", status="open")
    store.record_cognition(
        viewer["id"],
        record_type="thread",
        record_id=secret_thread["id"],
        stance="unaware",
        from_position_id=pos["id"],
    )
    orig_scope = store.record_scope

    def _scope(*, record_type, record_id, **kwargs):
        if record_type == "entity" and record_id == secret["id"]:
            return {
                "record_type": record_type,
                "record_id": record_id,
                "allowed": False,
                "epistemic": "unknown",
                "reason": "pov_hidden",
                "evidence_state": "unverifiable",
                "coverage_gap": False,
            }
        return orig_scope(record_type=record_type, record_id=record_id, **kwargs)

    monkeypatch.setattr(store, "record_scope", _scope)
    service = ChapterSettlementService(store, notes_root=tmp_path)
    service.save_author_settlement(
        chapter["id"],
        {
            "actual_exit_state": {},
            "new_facts": ["林夜点燃灯火", "暗影首领潜入"],
            "resolved_threads": ["暗线计划"],
        },
    )
    ctx = AgentToolContext(
        project_id="alpha",
        session_id="pov-s1",
        turn_id="t1",
        run_id="r1",
        attempt_id="a1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "chapter_id": chapter["id"],
            "scope": "pov",
            "viewer_entity_id": viewer["id"],
            "story_position_id": pos["id"],
        },
    )
    result = _invoke_tool("propose_canon_from_settlement", ctx, {})
    assert result["status"] == "staged"
    stored = store.get_proposal(result["proposal"]["proposal_id"])
    subjects = {a.get("subject_entity_id") for a in stored["payload"]["actions"] if a["type"] == "record_fact"}
    assert subjects == {viewer["id"]}
    assert secret["id"] not in subjects
    assert not any(a["type"] == "update_thread_status" for a in stored["payload"]["actions"])
    assert any(item["text"] == "暗影首领潜入" for item in result["unmatched_items"])
    assert any(item["text"] == "暗线计划" for item in result["unmatched_items"])
