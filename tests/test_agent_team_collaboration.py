"""Tests for Agent Team Collaboration: dual-trigger activation, status/budget API,
license gating, prompt guidance, and v34 schema migration dropping legacy task tables.
"""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from backend import licensing, main
from backend.agent_child_policy import (
    DEFAULT_CHILD_CONCURRENCY,
    DEFAULT_CHILD_POLICY,
    DEFAULT_ROOT_REQUEST_LIMIT,
)
from backend.agent_child_runner import ReadonlyChildRunner
from backend.agent_child_scope import build_scope_fact
from backend.agent_harness import instructions_for
from backend.agent_store import AgentStore
from backend.agent_store_schema import AGENT_SCHEMA_VERSION, agent_task_tables
from backend.agent_tools import AgentToolContext
from backend.story_state import StoryStateStore

OBSOLETE_TASK_TABLES = (
    "agent_v2_task_batch_controls",
    "agent_v2_task_batch_items",
    "agent_v2_task_batches",
    "agent_v2_task_sessions",
    "agent_v2_task_summaries",
    "agent_v2_task_decisions",
    "agent_v2_task_items",
    "agent_v2_tasks",
)


def _keypair() -> tuple[Ed25519PrivateKey, str]:
    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    ).hex()
    return private, public_hex


def _license_document(private: Ed25519PrivateKey, features: list[str]) -> dict:
    payload = {
        "v": 1,
        "license_id": "yxb_team_collab_0001",
        "product": "yanxu-story",
        "plan": "buyout",
        "issued_at": "2026-12-28T00:00:00Z",
        "holder": "作者甲",
        "features": features,
        "nonce": "n-team-collab",
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    sig = base64.urlsafe_b64encode(private.sign(canonical.encode("utf-8"))).decode().rstrip("=")
    return {"payload": payload, "sig": sig}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    from backend.project_context import ProjectContextRegistry

    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    monkeypatch.setitem(main.config["storage"], "plugins_dir", str(tmp_path / "plugins"))
    monkeypatch.setattr(
        main,
        "_project_contexts",
        ProjectContextRegistry(default_project_id=main._story_project_id),
    )
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture()
def license_writer(monkeypatch, tmp_path):
    private, public_hex = _keypair()
    path = tmp_path / "config" / "license.json"
    monkeypatch.setenv("STORYIDE_LICENSE_FILE", str(path))
    monkeypatch.setattr(licensing, "_PUBLIC_KEY_HEX", public_hex)

    def write(features: list[str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(_license_document(private, features), ensure_ascii=False),
            encoding="utf-8",
        )

    return write


def _create_session(client: TestClient, project_id: str | None = None) -> dict:
    url = "/api/agent/sessions"
    if project_id:
        url += f"?project_id={project_id}"
    resp = client.post(url, json={"title": "协作测试会话"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return body["session"] if "session" in body else body


def test_default_state_and_author_toggle_roundtrip(client: TestClient) -> None:
    session = _create_session(client)
    sid = session["id"]
    assert session["team_collaboration_enabled"] is False
    assert session["team_collaboration_source"] == "none"

    get_resp = client.get(f"/api/agent/sessions/{sid}/team-collaboration")
    assert get_resp.status_code == 200, get_resp.text
    data = get_resp.json()
    assert data["enabled"] is False
    assert data["source"] == "none"
    assert data["licensed"] is True
    assert data["policy"]["max_children_per_parent"] == DEFAULT_CHILD_POLICY.max_children_per_parent
    assert data["policy"]["max_concurrency"] == DEFAULT_CHILD_CONCURRENCY
    assert data["policy"]["root_request_limit"] == DEFAULT_ROOT_REQUEST_LIMIT
    assert data["counts"]["total"] == 0
    assert data["counts"]["active"] == 0
    assert data["child_runs"] == []

    enable_resp = client.patch(
        f"/api/agent/sessions/{sid}/team-collaboration",
        json={"enabled": True},
    )
    assert enable_resp.status_code == 200, enable_resp.text
    enabled = enable_resp.json()
    assert enabled["enabled"] is True
    assert enabled["source"] == "author"

    # Session list & timeline reflect persisted state.
    timeline = client.get(f"/api/agent/sessions/{sid}").json()
    assert timeline["session"]["team_collaboration_enabled"] is True
    assert timeline["session"]["team_collaboration_source"] == "author"

    sessions = client.get("/api/agent/sessions").json()["sessions"]
    matched = next(item for item in sessions if item["id"] == sid)
    assert matched["team_collaboration_enabled"] is True
    assert matched["team_collaboration_source"] == "author"

    disable_resp = client.patch(
        f"/api/agent/sessions/{sid}/team-collaboration",
        json={"enabled": False},
    )
    assert disable_resp.status_code == 200, disable_resp.text
    disabled = disable_resp.json()
    assert disabled["enabled"] is False
    assert disabled["source"] == "none"


def test_team_collaboration_respects_project_isolation(client: TestClient) -> None:
    beta_resp = client.post("/api/story/projects", json={"name": "隔离测试项目", "project_id": "beta"})
    assert beta_resp.status_code in {200, 201}, beta_resp.text
    beta_id = beta_resp.json().get("project_id") or beta_resp.json().get("id") or beta_resp.json().get("project", {}).get("id")
    session = _create_session(client)
    sid = session["id"]
    other_get = client.get(f"/api/agent/sessions/{sid}/team-collaboration?project_id={beta_id}")
    assert other_get.status_code == 404
    other_patch = client.patch(
        f"/api/agent/sessions/{sid}/team-collaboration?project_id={beta_id}",
        json={"enabled": True},
    )
    assert other_patch.status_code == 404


def test_team_collaboration_license_gate(
    client: TestClient,
    monkeypatch,
    license_writer,
) -> None:
    monkeypatch.setitem(main.config["licensing"], "enforce", True)
    session = _create_session(client)
    sid = session["id"]

    # GET always succeeds and reports licensed=False so UI can show CapabilityNotice gracefully.
    get_resp = client.get(f"/api/agent/sessions/{sid}/team-collaboration")
    assert get_resp.status_code == 200, get_resp.text
    assert get_resp.json()["licensed"] is False

    # Enabling without agent.child_runs returns 403 license_required.
    blocked = client.patch(
        f"/api/agent/sessions/{sid}/team-collaboration",
        json={"enabled": True},
    )
    assert blocked.status_code == 403, blocked.text
    detail = blocked.json()["detail"]
    assert detail["code"] == "license_required"
    assert detail["capability"] == "agent.child_runs"

    # Disabling stays allowed even when unlicensed.
    disabled = client.patch(
        f"/api/agent/sessions/{sid}/team-collaboration",
        json={"enabled": False},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["enabled"] is False

    # With agent.child_runs license, GET shows licensed=True and PATCH succeeds.
    license_writer(["agent.child_runs"])
    licensed_get = client.get(f"/api/agent/sessions/{sid}/team-collaboration")
    assert licensed_get.status_code == 200
    assert licensed_get.json()["licensed"] is True
    allowed = client.patch(
        f"/api/agent/sessions/{sid}/team-collaboration",
        json={"enabled": True},
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["enabled"] is True
    assert allowed.json()["source"] == "author"


def test_agent_self_activates_team_collaboration_on_child_admission(tmp_path: Path) -> None:
    import asyncio
    from types import SimpleNamespace

    story_store = StoryStateStore(tmp_path, project_id="alpha")
    store = AgentStore(story_store)
    session = store.create_session(title="自启测试")
    assert session["team_collaboration_enabled"] is False
    assert session["team_collaboration_source"] == "none"

    turn = store.create_turn(
        session["id"],
        request_id="req-1",
        prompt="并行核查多章",
        provider="stub",
        model="stub-model",
    )
    turn_id = turn["id"]
    attempt_id = turn["current_attempt_id"]
    attempt = store.get_attempt(attempt_id)
    assert attempt is not None
    run_id = attempt["run_id"]

    from backend.agent_runtime.artifact_read_tool import ARTIFACT_READ_TOOL_NAME

    # Minimal readonly registry with a read tool + readback artifact tool.
    class _FakeRegistry:
        def definitions(self):
            return [
                SimpleNamespace(name="read_chapter", access="read", category="story.read"),
                SimpleNamespace(name=ARTIFACT_READ_TOOL_NAME, access="read", category="runtime"),
            ]

    scope_fact = build_scope_fact({"scope": "author"})
    context = AgentToolContext(
        project_id="alpha",
        session_id=session["id"],
        turn_id=turn_id,
        run_id=run_id,
        attempt_id=attempt_id,
        store=story_store,
        notes_root=tmp_path,
        workspace_root=tmp_path,
        operation_journal=store,
        authorization_mode="auto",
        context_snapshot={"scope": "author"},
    )
    runner = ReadonlyChildRunner(
        registry=_FakeRegistry(),
        journal=store,
        story_store=story_store,
        notes_root=tmp_path,
        stream_fn=None,
        model=None,
        parent_context=context,
        scope_fact=scope_fact,
        scope_refs=(),
        scope_validator=lambda _ref: True,
        parent_remaining_budget=32.0,
        visible_tool_names=("read_chapter", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child_auto_001",
        root_task_id=turn_id,
        root_budget_limit=64.0,
    )
    started = asyncio.run(
        runner.start(
            {
                "instruction": "核查第一章人物动机",
                "material_refs": [],
                "tools": ["read_chapter"],
                "budget": 4,
                "call_id": "call-1",
                "model_action_id": "act-1",
            }
        )
    )
    assert started["status"] == "waiting", started
    updated = store.get_session(session["id"])
    assert updated is not None
    assert updated["team_collaboration_enabled"] is True
    assert updated["team_collaboration_source"] == "agent"

    # Author explicitly enabling keeps source='author' even after another child admission.
    store.update_session_team_collaboration(session["id"], True, source="author")
    runner2 = ReadonlyChildRunner(
        registry=_FakeRegistry(),
        journal=store,
        story_store=story_store,
        notes_root=tmp_path,
        stream_fn=None,
        model=None,
        parent_context=context,
        scope_fact=scope_fact,
        scope_refs=(),
        scope_validator=lambda _ref: True,
        parent_remaining_budget=32.0,
        visible_tool_names=("read_chapter", ARTIFACT_READ_TOOL_NAME),
        child_run_id_factory=lambda: "child_auto_002",
        root_task_id=turn_id,
        root_budget_limit=64.0,
    )
    started2 = asyncio.run(
        runner2.start(
            {
                "instruction": "核查第二章时间线",
                "material_refs": [],
                "tools": ["read_chapter"],
                "budget": 4,
                "call_id": "call-2",
                "model_action_id": "act-2",
            }
        )
    )
    assert started2["status"] == "waiting", started2
    updated2 = store.get_session(session["id"])
    assert updated2 is not None
    assert updated2["team_collaboration_enabled"] is True
    assert updated2["team_collaboration_source"] == "author"


def test_team_collaboration_prompt_guidance(tmp_path: Path) -> None:
    story_store = StoryStateStore(tmp_path, project_id="alpha")

    def _ctx(enabled: bool, source: str, licensed: bool) -> AgentToolContext:
        return AgentToolContext(
            project_id="alpha",
            session_id="s1",
            turn_id="t1",
            run_id="r1",
            attempt_id="a1",
            store=story_store,
            notes_root=tmp_path,
            workspace_root=tmp_path,
            authorization_mode="auto",
            context_snapshot={
                "_team_collaboration_enabled": enabled,
                "_team_collaboration_source": source,
                "_team_collaboration_licensed": licensed,
            },
        )

    enabled_text = instructions_for(_ctx(True, "author", True))
    assert "Team collaboration mode is active" in enabled_text
    assert "delegate_readonly_analysis" in enabled_text

    standby_text = instructions_for(_ctx(False, "none", True))
    assert "Team collaboration mode is active" not in standby_text
    assert "delegate_readonly_analysis" in standby_text
    assert "autonomously" in standby_text

    unlicensed_text = instructions_for(_ctx(False, "none", False))
    assert "Team collaboration mode is active" not in unlicensed_text
    assert "Team collaboration (on-demand)" not in unlicensed_text

    # Self-activating team collaboration mid-turn must not break resume checkpoint fingerprinting.
    from backend.agent_harness import canonical_instructions_for_fingerprint

    assert canonical_instructions_for_fingerprint(enabled_text) == canonical_instructions_for_fingerprint(standby_text)
    assert canonical_instructions_for_fingerprint(enabled_text) == canonical_instructions_for_fingerprint(unlicensed_text)


def test_team_collaboration_budget_and_counts_endpoint(client: TestClient, tmp_path: Path) -> None:
    session = _create_session(client)
    sid = session["id"]
    story_store = StoryStateStore(tmp_path, project_id=main._story_project_id)
    store = AgentStore(story_store)
    turn = store.create_turn(
        sid,
        request_id="req-budget",
        prompt="检查预算统计",
        provider="stub",
        model="stub-model",
    )
    turn_id = turn["id"]
    attempt_id = turn["current_attempt_id"]
    attempt = store.get_attempt(attempt_id)
    assert attempt is not None
    run_id = attempt["run_id"]
    store.ensure_root_budget(turn_id, limit=32.0)
    scope_fact = build_scope_fact({"resolved_knowledge_mode": "author", "work_scope": "project"})
    store.register_child_run_admitted(
        child_run_id="child_stats_1",
        parent_turn_id=turn_id,
        parent_attempt_id=attempt_id,
        parent_run_id=run_id,
        parent_task_id=turn_id,
        spawn_identity="spawn_stats_1",
        call_id="c1",
        model_action_id="m1",
        profile="readonly-analysis",
        instruction="统计子任务一",
        material_refs=(),
        tools=("read_chapter",),
        dropped_tools=(),
        result_schema={},
        budget_unit="model_requests",
        budget_reserved=6.0,
        budget_requested=6.0,
        scope_fact=scope_fact,
        root_task_id=turn_id,
        root_budget_limit=32.0,
    )
    resp = client.get(f"/api/agent/sessions/{sid}/team-collaboration")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["active_turn_id"] == turn_id
    assert payload["counts"]["total"] == 1
    assert payload["counts"]["active"] == 1
    assert payload["counts"]["planned"] == 1
    assert payload["budget"]["root_limit"] == 32.0
    assert payload["budget"]["child_reserved"] == 6.0
    assert payload["budget"]["child_used"] == 0.0
    assert len(payload["child_runs"]) == 1
    assert payload["child_runs"][0]["child_run_id"] == "child_stats_1"


def test_fresh_db_has_no_task_tables_and_v33_migrates_cleanly(tmp_path: Path) -> None:
    fresh_dir = tmp_path / "fresh"
    fresh_store = StoryStateStore(fresh_dir, project_id="alpha")
    fresh_agent = AgentStore(fresh_store)
    assert AgentStore.get_agent_schema_version(fresh_store) == AGENT_SCHEMA_VERSION
    assert AGENT_SCHEMA_VERSION == 34
    with fresh_agent._connect() as conn:
        tables = agent_task_tables(conn)
        for obsolete in OBSOLETE_TASK_TABLES:
            assert obsolete not in tables, obsolete
        session_cols = {
            str(row[1]) for row in conn.execute("PRAGMA table_info(agent_v2_sessions)").fetchall()
        }
        assert "team_collaboration_enabled" in session_cols
        assert "team_collaboration_source" in session_cols

    # Simulate a legacy v33 database that still has all 8 task tables and lacks the new columns.
    legacy_dir = tmp_path / "legacy"
    legacy_store = StoryStateStore(legacy_dir, project_id="alpha")
    legacy_agent = AgentStore(legacy_store)
    with legacy_agent._connect() as conn:
        conn.execute("UPDATE agent_v2_schema_meta SET schema_version = 33 WHERE id = 1")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_v2_tasks (
                task_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, request_id TEXT NOT NULL,
                request_hash TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'planned', control_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_v2_task_items (
                item_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
                target_kind TEXT NOT NULL, target_id TEXT NOT NULL, base_version TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '', ordinal INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_v2_task_sessions (
                link_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
                item_id TEXT, session_id TEXT NOT NULL, relation TEXT NOT NULL DEFAULT 'continuation',
                request_id TEXT NOT NULL, request_hash TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_v2_task_summaries (
                summary_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
                item_id TEXT, revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending_review', content_text TEXT NOT NULL,
                source_turn_id TEXT, source_artifact_id TEXT, source_version TEXT,
                request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
                stale_reason TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_v2_task_decisions (
                decision_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
                item_id TEXT, revision INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'proposed', content_text TEXT NOT NULL,
                source_turn_id TEXT, source_artifact_id TEXT, source_version TEXT,
                source_summary_id TEXT, accepted_at TEXT,
                request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
                accept_request_id TEXT, accept_request_hash TEXT,
                stale_reason TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_v2_task_batches (
                batch_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
                request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'planned', control_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_v2_task_batch_items (
                batch_item_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
                batch_id TEXT NOT NULL, item_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
                turn_id TEXT, attempt_id TEXT, run_id TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_v2_task_batch_controls (
                control_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, task_id TEXT NOT NULL,
                batch_id TEXT NOT NULL, request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
                action TEXT NOT NULL, expected_control_version INTEGER NOT NULL,
                result_control_version INTEGER NOT NULL, result_status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO agent_v2_sessions "
            "(id, project_id, agent_id, title, authorization_mode, message_history_json, created_at, updated_at) "
            "VALUES ('old_s1', 'alpha', '', '老会话', 'auto', '[]', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute("ALTER TABLE agent_v2_sessions DROP COLUMN team_collaboration_enabled")
        conn.execute("ALTER TABLE agent_v2_sessions DROP COLUMN team_collaboration_source")
        conn.commit()

    # Reopening AgentStore should migrate v33 -> v34 cleanly.
    migrated = AgentStore(StoryStateStore(legacy_dir, project_id="alpha"))
    assert AgentStore.get_agent_schema_version(migrated.story_store) == 34
    with migrated._connect() as conn:
        tables = agent_task_tables(conn)
        for obsolete in OBSOLETE_TASK_TABLES:
            assert obsolete not in tables, obsolete
    old_session = migrated.get_session("old_s1")
    assert old_session is not None
    assert old_session["team_collaboration_enabled"] is False
    assert old_session["team_collaboration_source"] == "none"
