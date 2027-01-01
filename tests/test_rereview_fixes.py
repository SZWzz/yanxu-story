"""Regression tests for all items in backend_rereview_report.md (B1-B6)."""

from __future__ import annotations

import asyncio
import base64
import os
import sqlite3
import zipfile
from pathlib import Path

import pytest

from backend.agent_simulation_runner import SimulationRunner
from backend.agent_simulations import SimulationStore
from backend.export import process_media_for_export
from backend.plugin_environment import MAX_WHEEL_UNCOMPRESSED_BYTES, PluginEnvironmentError, _validate_wheel_archive
from backend.provider_credentials import provider_credentials_path
from backend.story_backup import BackupError, _scope_agent_snapshot, _scope_goal_snapshot, _scope_simulation_snapshot
from backend.story_simulation_rules import SimulationCastMember


_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_b2_scope_agent_snapshot_avoids_sql_3vl_event_leak(tmp_path: Path) -> None:
    db = tmp_path / "agent.sqlite3"
    conn = sqlite3.connect(db)
    try:
        conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, project_id TEXT)")
        conn.execute("CREATE TABLE groups (group_id TEXT PRIMARY KEY, namespace TEXT)")
        conn.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, namespace TEXT, run_id TEXT)")
        conn.execute("CREATE TABLE events (id TEXT PRIMARY KEY, group_id TEXT, run_id TEXT, payload TEXT)")
        conn.execute("INSERT INTO groups VALUES ('g_a', 'alpha'), ('g_b', 'beta')")
        conn.execute("INSERT INTO tasks VALUES ('t_a', 'alpha', 'r_a'), ('t_b', 'beta', 'r_b')")
        conn.executemany(
            "INSERT INTO events VALUES (?, ?, ?, ?)",
            [
                ("e_a_group", "g_a", None, "keep-group"),
                ("e_a_run", None, "r_a", "keep-run"),
                ("e_b_group", "g_b", None, "drop-group"),
                ("e_b_run", None, "r_b", "drop-run"),
                ("e_null", None, None, "drop-null"),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    _scope_agent_snapshot(db, "alpha")

    conn = sqlite3.connect(db)
    try:
        kept = {row[0] for row in conn.execute("SELECT id FROM events").fetchall()}
    finally:
        conn.close()
    assert kept == {"e_a_group", "e_a_run"}


def test_b3_router_honors_next_actors_converge_and_closed_guard(tmp_path: Path) -> None:
    cast = [
        SimulationCastMember(actor_id="dir", name="Director", role_kind="director"),
        SimulationCastMember(actor_id="alice", name="Alice", role_kind="character"),
        SimulationCastMember(actor_id="bob", name="Bob", role_kind="character"),
    ]
    seen_actors: list[str] = []

    async def invoke(actor, messages, context):
        seen_actors.append(actor.actor_id)
        if len(seen_actors) == 1:
            return {"public_text": "go bob", "next_actors": ["bob"], "converge": False}
        if len(seen_actors) == 2:
            # Passing non-empty next_actors WITH converge=True must not raise ContractError.
            return {"public_text": "done", "next_actors": ["alice"], "converge": True}
        return {"public_text": "should not run", "converge": True}

    async def run() -> None:
        store = SimulationStore(tmp_path / "sim.sqlite3")
        try:
            runner = SimulationRunner(store, actor_invoker=invoke)
            room = await runner.create_room(
                project_id="alpha",
                title="router-test",
                room_mode="simulation",
                topology_kind="router",
                max_rounds=5,
                cast=cast,
            )
            gid = room["group_id"]
            r1 = await runner.step(project_id="alpha", group_id=gid)
            assert r1["actor_ids"] == ["dir"]
            r2 = await runner.step(project_id="alpha", group_id=gid)
            assert r2["actor_ids"] == ["bob"]
            assert r2["group_status"] == "completed"
            # Stepping a closed room must return completed without invoking again.
            r3 = await runner.step(project_id="alpha", group_id=gid)
            assert r3["status"] == "completed"
            assert r3["actor_ids"] == []
            assert seen_actors == ["dir", "bob"]
        finally:
            store.close()

    asyncio.run(run())


def test_b4_export_blocks_storyide_images_and_escapes_alt_text(tmp_path: Path) -> None:
    notes_dir = tmp_path / "vault"
    secret_dir = notes_dir / ".storyide" / "projects" / "beta"
    secret_dir.mkdir(parents=True)
    secret_img = secret_dir / "secret.png"
    secret_img.write_bytes(_TINY_PNG)

    public_img = notes_dir / "ok.png"
    public_img.write_bytes(_TINY_PNG)

    md = (
        "![s](/api/media/.storyide/projects/beta/secret.png)\n"
        "![[.storyide/projects/beta/secret.png]]\n"
        "![ok](ok.png)\n"
        "![[missing.png|<script>alert(1)</script>]]"
    )
    rendered = process_media_for_export(md, notes_dir, notes_dir)
    assert "data:image/png;base64," in rendered
    assert rendered.count("data:image/png;base64,") == 1
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered


def test_b5_delete_binding_lease_wildcard_and_claim_run_recovery(tmp_path: Path) -> None:
    store = SimulationStore(tmp_path / "sim.sqlite3")
    try:
        conn = store._meta_conn
        conn.execute(
            "CREATE TABLE IF NOT EXISTS leases ("
            "resource TEXT PRIMARY KEY, holder TEXT, token TEXT, fencing_token INTEGER, expires_at REAL)"
        )
        conn.execute("INSERT INTO leases VALUES ('group:sim_1:turn', 'h', 't', 1, 9999999999)")
        conn.execute("INSERT INTO leases VALUES ('group:sim_10:turn', 'h', 't', 1, 9999999999)")
        conn.execute("INSERT INTO leases VALUES ('group:simX1:turn', 'h', 't', 1, 9999999999)")
        conn.execute(
            "INSERT INTO story_simulation_bindings "
            "(project_id, group_id, title, room_mode, topology_kind, max_rounds, chapter_id, cast_json, status, last_error, created_at, updated_at) "
            "VALUES ('alpha', 'sim_1', 't', 'simulation', 'round_robin', 2, '', '[]', 'idle', '', 1, 1)"
        )
        conn.commit()

        assert store.delete_binding("alpha", "sim_1") is True
        remaining = {row[0] for row in conn.execute("SELECT resource FROM leases").fetchall()}
        assert remaining == {"group:sim_10:turn", "group:simX1:turn"}

        # Legacy row with expires_at=0 must be reclaimed.
        conn.execute(
            "INSERT INTO story_simulation_run_reservations "
            "(project_id, group_id, run_token, acquired_at, owner_boot_id, expires_at) "
            "VALUES ('alpha', 'room_legacy', 'tok', 1.0, '', 0.0)"
        )
        conn.commit()
        assert store.claim_run("alpha", "room_legacy") is True

        # Dead PID row must be reclaimed even when expires_at is in the future.
        conn.execute(
            "INSERT INTO story_simulation_run_reservations "
            "(project_id, group_id, run_token, acquired_at, owner_boot_id, expires_at) "
            "VALUES ('alpha', 'room_dead', 'tok', 1.0, '999999', 9999999999.0)"
        )
        conn.commit()
        assert store.claim_run("alpha", "room_dead") is True
    finally:
        store.close()


def test_a_second_simulation_cannot_signal_or_unlock_the_active_writer(tmp_path, monkeypatch):
    if os.name == "nt":
        def forbidden(*_args):
            pytest.fail("Windows process liveness must not use os.kill")

        monkeypatch.setattr(os, "kill", forbidden)
    path = tmp_path / "sim.sqlite3"
    first = SimulationStore(path)
    second = SimulationStore(path)
    try:
        assert first.claim_run("alpha", "room")
        assert not second.claim_run("alpha", "room")
        second.release_run("alpha", "room")
        assert not second.claim_run("alpha", "room")
        first.release_run("alpha", "room")
        assert second.claim_run("alpha", "room")
    finally:
        first.close()
        second.close()


def test_late_simulation_cleanup_cannot_unlock_a_new_run_after_expiration(tmp_path):
    path = tmp_path / "sim.sqlite3"
    first = SimulationStore(path)
    second = SimulationStore(path)
    try:
        assert first.claim_run("alpha", "room")
        first._meta_conn.execute("UPDATE story_simulation_run_reservations SET expires_at=0")
        first._meta_conn.commit()
        assert second.claim_run("alpha", "room")
        first.release_run("alpha", "room")
        remaining = first._meta_conn.execute(
            "SELECT COUNT(*) FROM story_simulation_run_reservations WHERE project_id='alpha' AND group_id='room'"
        ).fetchone()
        assert remaining[0] == 1
        second.release_run("alpha", "room")
        assert first.claim_run("alpha", "room")
    finally:
        first.close()
        second.close()


def test_b6_wheel_validation_account_namespace_and_goal_fail_closed(tmp_path: Path, monkeypatch) -> None:
    pth_wheel = tmp_path / "bad_pth.whl"
    with zipfile.ZipFile(pth_wheel, "w") as zf:
        zf.writestr("evil.pth", "import os")
    with pytest.raises(PluginEnvironmentError, match=r"\.pth"):
        _validate_wheel_archive(pth_wheel, max_total_bytes=MAX_WHEEL_UNCOMPRESSED_BYTES)

    sym_wheel = tmp_path / "bad_sym.whl"
    with zipfile.ZipFile(sym_wheel, "w") as zf:
        info = zipfile.ZipInfo("link")
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(PluginEnvironmentError, match="符号链接"):
        _validate_wheel_archive(sym_wheel, max_total_bytes=MAX_WHEEL_UNCOMPRESSED_BYTES)

    monkeypatch.setenv("STORYIDE_PROVIDER_CONFIG_FILE", str(tmp_path / "providers.json"))
    for bad_account in ("../escape", "a/b", "a\\b", "..", "."):
        monkeypatch.setattr("backend.provider_credentials.account_secrets_namespace", lambda a=bad_account: a)
        with pytest.raises(ValueError, match="invalid account secrets namespace"):
            provider_credentials_path()

    goal_src = tmp_path / "goals.sqlite3"
    goal_dst = tmp_path / "goals_scoped.sqlite3"
    conn = sqlite3.connect(goal_src)
    try:
        conn.execute("CREATE TABLE goal_records (id TEXT, namespace TEXT)")
        conn.execute("CREATE TABLE unknown_unowned (id TEXT)")
        conn.execute("INSERT INTO unknown_unowned VALUES ('row1')")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(BackupError, match="unknown_unowned"):
        _scope_goal_snapshot(goal_src, goal_dst, "alpha")

    sim_db = tmp_path / "sim_scope.sqlite3"
    conn = sqlite3.connect(sim_db)
    try:
        conn.execute("CREATE TABLE story_simulation_bindings (project_id TEXT, group_id TEXT)")
        conn.execute("CREATE TABLE runs (run_id TEXT)")
        conn.execute("INSERT INTO story_simulation_bindings VALUES (NULL, 'g_null'), ('beta', 'g_b'), ('alpha', 'g_a')")
        conn.execute("INSERT INTO runs VALUES (NULL)")
        conn.commit()
    finally:
        conn.close()
    _scope_simulation_snapshot(sim_db, "alpha")
    conn = sqlite3.connect(sim_db)
    try:
        assert conn.execute("SELECT group_id FROM story_simulation_bindings").fetchall() == [("g_a",)]
        assert conn.execute("SELECT run_id FROM runs").fetchall() == []
    finally:
        conn.close()
