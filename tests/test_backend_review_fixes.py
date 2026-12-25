"""Focused regression tests for P0/P1 findings from backend_review_report.md."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.auth.csrf import CsrfOriginMiddleware
from backend.document_service import DocumentService
from backend.http.errors import http_exception_handler
from backend.plugin_environment import PluginEnvironmentError, _install_frozen_wheels
from backend.project_service import _read_project_deletion_journal
from backend.story_backup import BackupError, _scope_agent_snapshot, _scope_goal_snapshot, _scope_simulation_snapshot
from backend.story_simulation_convergence import build_prose_writing_prompt
from backend.story_state import StoryStateError, StoryStateStore
from backend.vault_notes import get_note_content
from backend.vault_paths import validate_path_security


def test_c1_blocks_storyide_paths_and_non_markdown_reads(tmp_path: Path) -> None:
    secret_dir = tmp_path / ".storyide"
    secret_dir.mkdir()
    secret_note = secret_dir / "projects" / "other" / "notes" / "secret.md"
    secret_note.parent.mkdir(parents=True)
    secret_note.write_text("top secret", encoding="utf-8")
    token_file = secret_dir / "share_tokens.json"
    token_file.write_text('{"tok": "secret"}', encoding="utf-8")

    # Default project notes_root == vault_root must deny .storyide traversal.
    assert validate_path_security(str(tmp_path), secret_note) is False
    assert validate_path_security(str(tmp_path), token_file) is False
    assert get_note_content(str(tmp_path), ".storyide/projects/other/notes/secret.md") is None
    assert get_note_content(str(tmp_path), ".storyide/share_tokens.json") is None

    # Non-default project notes_root inside .storyide/projects/<pid>/notes still works.
    assert validate_path_security(str(secret_note.parent), secret_note) is True
    assert get_note_content(str(secret_note.parent), "secret.md") == "top secret"

    # Non-markdown files outside .storyide are also refused by get_note_content.
    raw_json = tmp_path / "vault_owner.json"
    raw_json.write_text("{}", encoding="utf-8")
    assert get_note_content(str(tmp_path), "vault_owner.json") is None

    # DocumentService.normalize_path also rejects .storyide segments.
    store = StoryStateStore(tmp_path, project_id="default")
    svc = DocumentService(store, tmp_path)
    with pytest.raises(StoryStateError, match="reserved state directory"):
        svc.normalize_path(".storyide/share_tokens.json")


def test_c2_plugin_proxy_sanitizes_headers_and_sandboxes_html(monkeypatch, tmp_path: Path) -> None:
    from backend.http.rate_limits import create_limiter
    from backend.http.routers import discovery

    class FakeManager:
        def route(self, plugin_name, **kwargs):
            return {
                "status": 200,
                "headers": {
                    "Content-Type": "text/html; charset=utf-8",
                    "Set-Cookie": "evil=1",
                    "Access-Control-Allow-Origin": "*",
                    "Content-Security-Policy": "default-src *",
                },
                "body": base64.b64encode(b"<script>alert(1)</script>").decode("ascii"),
            }

    monkeypatch.setattr(discovery, "get_plugin_manager", lambda: FakeManager())
    app = FastAPI()
    app.state.limiter = create_limiter(enabled=False)
    app.include_router(discovery.api_router, prefix="/api")
    client = TestClient(app)

    page = client.get("/api/plugins/demo/pages/home/index.html")
    assert page.status_code == 200
    assert "set-cookie" not in page.headers
    assert "access-control-allow-origin" not in page.headers
    assert "sandbox allow-scripts" in page.headers["content-security-policy"]
    assert "allow-same-origin" not in page.headers["content-security-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"

    non_page = client.get("/api/plugins/demo/raw/evil.html")
    assert non_page.status_code == 200
    assert non_page.headers["content-disposition"] == "attachment"
    assert non_page.headers["content-type"] == "application/octet-stream"
    assert "sandbox" in non_page.headers["content-security-policy"]


def test_c3_frozen_wheel_rejects_pth_files(tmp_path: Path) -> None:
    wheel = tmp_path / "evil-1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as zf:
        zf.writestr(
            "evil-1.0.dist-info/WHEEL",
            "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        zf.writestr("evil.pth", "import os; os.system('echo pwned')\n")
    with pytest.raises(PluginEnvironmentError, match="\\.pth"):
        _install_frozen_wheels([wheel], tmp_path / "site-packages")


def test_c4_scope_agent_snapshot_prunes_harness_control_tables(tmp_path: Path) -> None:
    db = tmp_path / "agent.sqlite3"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE tasks (task_id TEXT PRIMARY KEY, namespace TEXT, run_id TEXT);
        CREATE TABLE runs (run_id TEXT PRIMARY KEY);
        CREATE TABLE leases (resource TEXT PRIMARY KEY);
        CREATE TABLE budgets (reservation_id TEXT PRIMARY KEY, task_id TEXT, root_task_id TEXT);
        CREATE TABLE step_context_manifests (manifest_digest TEXT PRIMARY KEY, namespace TEXT);
        INSERT INTO tasks VALUES ('t_a', 'proj-a', 'r_a'), ('t_b', 'proj-b', 'r_b');
        INSERT INTO runs VALUES ('r_a'), ('r_b');
        INSERT INTO leases VALUES ('run:r_a'), ('run:r_b');
        INSERT INTO budgets VALUES ('res_a', 't_a', NULL), ('res_b', 't_b', NULL), ('res_null', NULL, NULL);
        INSERT INTO step_context_manifests VALUES ('d_a', 'proj-a'), ('d_b', 'proj-b');
        """
    )
    conn.commit()
    conn.close()

    _scope_agent_snapshot(db, "proj-a")

    conn = sqlite3.connect(db)
    try:
        assert [r[0] for r in conn.execute("SELECT task_id FROM tasks")] == ["t_a"]
        assert [r[0] for r in conn.execute("SELECT run_id FROM runs")] == ["r_a"]
        assert conn.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0
        assert [r[0] for r in conn.execute("SELECT reservation_id FROM budgets")] == ["res_a"]
        assert [r[0] for r in conn.execute("SELECT manifest_digest FROM step_context_manifests")] == ["d_a"]
    finally:
        conn.close()


def test_c5_restore_commit_preserves_profiles_resources_and_thread_payoff(tmp_path: Path) -> None:
    store = StoryStateStore(tmp_path, project_id="proj-1")
    ent = store.create_entity(kind="character", name="林昭")
    thread = store.create_thread(
        title="古玉线索",
        payoff_min_chapter=3,
        payoff_max_chapter=8,
        payoff_priority="high",
    )
    with store._connect() as conn:
        conn.execute(
            "INSERT INTO story_entity_profiles (project_id, entity_id, personality, updated_at) VALUES (?, ?, ?, ?)",
            ("proj-1", ent["id"], "沉稳", "2026-01-01T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO story_entity_resources (id, project_id, entity_id, name, category, unit, initial_value, created_at, updated_at) VALUES (?, ?, ?, ?, 'item', '件', '1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            ("res_1", "proj-1", ent["id"], "玉佩"),
        )
        conn.commit()
    commit = store.create_commit(message="snapshot with profile and resource")
    store.restore_commit(commit["id"])

    restored_thread = store.get_thread(thread["id"])
    assert restored_thread is not None
    assert restored_thread["payoff_min_chapter"] == 3
    assert restored_thread["payoff_max_chapter"] == 8
    assert restored_thread["payoff_priority"] == "high"
    with store._connect() as conn:
        assert conn.execute("SELECT personality FROM story_entity_profiles WHERE entity_id = ?", (ent["id"],)).fetchone()[0] == "沉稳"
        assert conn.execute("SELECT name FROM story_entity_resources WHERE id = 'res_1'").fetchone()[0] == "玉佩"


def test_c6_k03_backfill_preserves_owning_project_id(tmp_path: Path) -> None:
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    e1 = alpha.create_entity(kind="character", name="甲")
    e2 = alpha.create_entity(kind="character", name="乙")
    rel = alpha.create_relationship(source_entity_id=e1["id"], target_entity_id=e2["id"], relation_type="romantic")
    with alpha._connect() as conn:
        conn.execute("DELETE FROM relationship_episodes WHERE relationship_id = ?", (rel["id"],))
        conn.commit()

    # Opening "default" must backfill alpha's episode with project_id="alpha", NOT "default".
    StoryStateStore(tmp_path, project_id="default")
    with alpha._connect() as conn:
        rows = conn.execute(
            "SELECT project_id FROM relationship_episodes WHERE relationship_id = ?",
            (rel["id"],),
        ).fetchall()
    assert [r[0] for r in rows] == ["alpha"]


def test_c7_router_and_fanout_gather_topologies_advance(tmp_path: Path) -> None:
    from backend.agent_simulations import SimulationStore
    from backend.agent_simulation_runner import SimulationRunner

    async def fake_invoker(actor, messages, context):
        return {"public_text": f"{actor.name} 发言"}

    sim_store = SimulationStore(tmp_path / "sim.sqlite3")
    runner = SimulationRunner(sim_store, actor_invoker=fake_invoker)

    async def run_check():
        # Router topology with invoker that omits next_actors/converge must not crash.
        room = await runner.create_room(
            project_id="proj-1",
            title="路由测试",
            room_mode="simulation",
            topology_kind="router",
            max_rounds=2,
            cast=[
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "a", "role_kind": "character", "name": "陆沉", "entity_id": "ent_a"},
                {"actor_id": "b", "role_kind": "character", "name": "顾宁", "entity_id": "ent_b"},
            ],
        )
        res = await runner.run(project_id="proj-1", group_id=room["group_id"], max_steps=5)
        assert res["status"] in {"completed", "converged", "paused"}, res
        assert res["steps_executed"] >= 1

        # Fanout-gather must invoke gather director and complete within max_rounds.
        fg = await runner.create_room(
            project_id="proj-1",
            title="汇聚测试",
            room_mode="simulation",
            topology_kind="fanout_gather",
            max_rounds=1,
            cast=[
                {"actor_id": "director", "role_kind": "director", "name": "导演"},
                {"actor_id": "a", "role_kind": "character", "name": "陆沉", "entity_id": "ent_a"},
                {"actor_id": "b", "role_kind": "character", "name": "顾宁", "entity_id": "ent_b"},
            ],
        )
        s1 = await runner.step(project_id="proj-1", group_id=fg["group_id"])
        assert set(s1["actor_ids"]) == {"a", "b"}
        s2 = await runner.step(project_id="proj-1", group_id=fg["group_id"])
        assert s2["actor_ids"] == ["director"]
        assert s2["group_status"] == "completed"

    asyncio.run(run_check())


def test_c8_delete_binding_scopes_leases_to_room(tmp_path: Path) -> None:
    from backend.agent_simulations import SimulationStore

    store = SimulationStore(tmp_path / "sim.sqlite3")
    with store._lock:
        store._meta_conn.execute(
            "INSERT INTO story_simulation_bindings "
            "(project_id, group_id, title, topology_kind, max_rounds, cast_json, created_at, updated_at) "
            "VALUES ('proj-1', 'g1', 'Room 1', 'round_robin', 2, '[]', 1.0, 1.0)"
        )
        store._meta_conn.execute(
            "INSERT INTO leases (resource, holder, token, fencing_token, expires_at) "
            "VALUES ('group:g1', 'w1', 'tok1', 1, 9999999999.0), "
            "('group:other', 'w2', 'tok2', 2, 9999999999.0)"
        )
        store._meta_conn.commit()
    store.delete_binding("proj-1", "g1")
    with store._lock:
        remaining = [r[0] for r in store._meta_conn.execute("SELECT resource FROM leases").fetchall()]
    assert remaining == ["group:other"]


def test_h4_csrf_rejects_null_origin() -> None:
    inner = FastAPI()

    @inner.post("/api/mutate")
    async def mutate():
        return {"ok": True}

    inner.add_middleware(
        CsrfOriginMiddleware,
        enabled=True,
        allowed_origins=["http://127.0.0.1:8000"],
        secret="s" * 32,
        trusted_proxy=True,
    )
    client = TestClient(inner)
    resp = client.post("/api/mutate", headers={"Origin": "null"})
    assert resp.status_code == 403


def test_h5_deletion_journal_accepts_knowledge_deleting(tmp_path: Path) -> None:
    journal = tmp_path / "intent.json"
    journal.write_text(
        json.dumps(
            {
                "version": 1,
                "project_id": "alpha",
                "state": "knowledge_deleting",
                "project": {"id": "alpha", "name": "Alpha"},
                "storage_counts": {"documents": 0, "trash_documents": 0, "deliveries": 0},
            }
        ),
        encoding="utf-8",
    )
    loaded = _read_project_deletion_journal(journal, "alpha")
    assert loaded is not None and loaded["state"] == "knowledge_deleting"


def test_h7_goal_and_simulation_backup_scoping_handle_nulls(tmp_path: Path) -> None:
    goal_src = tmp_path / "goals.sqlite3"
    goal_dst = tmp_path / "goals_scoped.sqlite3"
    c = sqlite3.connect(goal_src)
    c.execute("CREATE TABLE goal_records (goal_id TEXT, namespace TEXT)")
    c.execute("INSERT INTO goal_records VALUES ('g1', 'proj-a'), ('g2', 'proj-b'), ('g3', NULL)")
    c.commit()
    c.close()
    _scope_goal_snapshot(goal_src, goal_dst, "proj-a")
    c2 = sqlite3.connect(goal_dst)
    assert [r[0] for r in c2.execute("SELECT goal_id FROM goal_records")] == ["g1"]
    c2.close()

    sim_db = tmp_path / "sim.sqlite3"
    s = sqlite3.connect(sim_db)
    s.executescript(
        """
        CREATE TABLE tasks (task_id TEXT, namespace TEXT, run_id TEXT);
        CREATE TABLE budgets (reservation_id TEXT, task_id TEXT, root_task_id TEXT);
        INSERT INTO tasks VALUES ('ta', 'proj-a', 'ra'), ('tb', 'proj-b', 'rb');
        INSERT INTO budgets VALUES ('b_a', 'ta', NULL), ('b_b', 'tb', NULL), ('b_null', NULL, NULL);
        """
    )
    s.commit()
    s.close()
    _scope_simulation_snapshot(sim_db, "proj-a")
    s2 = sqlite3.connect(sim_db)
    assert [r[0] for r in s2.execute("SELECT reservation_id FROM budgets")] == ["b_a"]
    s2.close()


def test_h12_convergence_prompt_uses_compiled_text(monkeypatch) -> None:
    import backend.story_simulation_convergence as conv

    monkeypatch.setattr(
        conv,
        "compile_style_rules",
        lambda *_args, **_kwargs: {"compiled_text": "冷峻短句，克制抒情"},
    )
    prompt = build_prose_writing_prompt(
        {
            "title": "第一章",
            "scene_goal": "试探",
            "summary": "双方交锋",
            "scene_beats": [],
            "resource_warnings": [],
        },
        book_blueprint={"style": {}},
    )
    assert "冷峻短句，克制抒情" in prompt


def test_p2_http_exception_handler_preserves_headers() -> None:
    app = FastAPI()
    app.add_exception_handler(HTTPException, http_exception_handler)

    @app.get("/limited")
    async def limited():
        raise HTTPException(status_code=429, detail="slow down", headers={"Retry-After": "42"})

    resp = TestClient(app).get("/limited")
    assert resp.status_code == 429
    assert resp.headers.get("retry-after") == "42"
