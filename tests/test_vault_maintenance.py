"""P0 & Vault Maintenance tests: backup defaults, snapshot stripping, API, and CLI."""

from __future__ import annotations

import json
import os
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from backend import main
from backend.agent_store import AgentStore
from backend.story_backup import (
    DEFAULT_BACKUP_KEEP,
    DEFAULT_BACKUP_MAX_BYTES,
    backup_directory,
    create_story_backup,
    ensure_fresh_backup,
    restore_story_backup,
)
from backend.story_state import StoryStateStore
from backend.vault_maintenance import inspect_vault_storage, run_vault_maintenance
from tests.child_process import run_python_child


def _seed_rich_vault(vault_root: Path, project_id: str = "alpha") -> tuple[StoryStateStore, AgentStore, str]:
    vault_root.mkdir(parents=True, exist_ok=True)
    story = StoryStateStore(vault_root, project_id=project_id)
    story.get_project()
    if project_id != "default":
        story.create_project(project_id=project_id, name="测试作品")
        story = StoryStateStore(vault_root, project_id=project_id)
    for i in range(20):
        story.create_entity(kind="character", name=f"角色{i}", summary="设定长文本" * 35)
    entities = story.list_entities(status=None)
    for step in range(12):
        if step > 0:
            target = entities[step % len(entities)]
            updated = story.update_entity(
                target["id"],
                expected_revision_id=target["revision_id"],
                summary=f"改版{step}" * 20,
            )
            entities[step % len(entities)] = updated
        story.create_commit(message=f"c-{step}")

    agent = AgentStore(story)
    session = agent.create_session(title="主线创作")
    history: list[dict] = []
    for i in range(5):
        history = [
            *history,
            {"role": "user", "content": f"问{i}: " + "故事细节" * 400},
            {"role": "assistant", "content": f"答{i}: " + "续写内容" * 400},
        ]
        turn = agent.create_turn(session["id"], request_id=f"r-{i}", prompt=f"问{i}")
        attempt = agent.claim_attempt(turn["current_attempt_id"], worker_id="w1")
        assert attempt is not None
        for d in range(15):
            agent.append_event(
                session["id"],
                turn_id=turn["id"],
                run_id=attempt["run_id"],
                attempt_id=attempt["id"],
                event_type="assistant_message_delta",
                status="running",
                payload={"text_delta": f"d{d}"},
                worker_id="w1",
                lease_token=attempt["lease_token"],
            )
        agent.finalize_success(
            attempt_id=attempt["id"],
            assistant_text=f"答{i}",
            result_history=history,
            worker_id="w1",
            lease_token=attempt["lease_token"],
            run_id=attempt["run_id"],
            assistant_event_payload={"text": f"答{i}"},
        )
    return story, agent, session["id"]


def test_p0_default_limits_and_non_stale_prune(tmp_path: Path) -> None:
    assert DEFAULT_BACKUP_KEEP == 7
    assert DEFAULT_BACKUP_MAX_BYTES == 1536 * 1024 * 1024

    notes = tmp_path / "vault"
    notes.mkdir()
    story = StoryStateStore(notes, project_id="alpha")
    bdir = backup_directory(story, notes)
    bdir.mkdir(parents=True)

    # Create 10 auto zips where the newest is fresh (not stale)
    now = time.time() - 3600
    for i in range(10):
        zp = bdir / f"auto-{i:02d}.zip"
        with zipfile.ZipFile(zp, "w") as archive:
            archive.writestr("manifest.json", "{}")
        os.utime(zp, (now + i, now + i))
    # Touch newest to current time so backup_is_stale is False
    newest = bdir / "auto-09.zip"
    os.utime(newest, None)

    created = ensure_fresh_backup(story, notes, max_age_seconds=24 * 3600)
    assert created is False
    remaining = sorted(p.name for p in bdir.glob("auto-*.zip"))
    assert len(remaining) == DEFAULT_BACKUP_KEEP
    assert remaining[-1] == "auto-09.zip"


def test_backup_strips_agent_noise_and_restores_with_exact_manifest_counts(tmp_path: Path) -> None:
    notes = tmp_path / "vault"
    story, agent, session_id = _seed_rich_vault(notes, "alpha")

    backup_zip = backup_directory(story, notes) / "manual-test.zip"
    create_story_backup(story, notes, backup_zip)
    assert backup_zip.is_file()

    # Restore must pass manifest counts 100% AND preserve session history / prompts / answers
    restored_root = tmp_path / "restored"
    restore_story_backup(backup_zip, restored_root, project_id="alpha")
    r_story = StoryStateStore(restored_root, project_id="alpha")
    r_agent = AgentStore(r_story)

    # In the restored DB, terminal delta events were stripped (except possibly watermark),
    # while non-delta completion events, prompts, answers, and session history are intact.
    r_events = r_agent.list_events(session_id, limit=500)
    assert len([e for e in r_events if e["type"] == "assistant_message_delta"]) == 0
    assert len([e for e in r_events if e["type"] == "run_finished"]) == 5
    r_session = r_agent.get_session(session_id)
    assert len(r_session["message_history"]) == 10
    assert r_session["message_history"] == agent.get_session(session_id)["message_history"]

    # Source DB keeps the latest 3 recent terminal turns' deltas intact (45),
    # while incremental cleanup already trimmed the oldest 2 turns on finalize!
    src_events = agent.list_events(session_id, limit=500)
    assert len([e for e in src_events if e["type"] == "assistant_message_delta"]) == 3 * 15


def test_vault_maintenance_inspect_and_api_routes(tmp_path: Path) -> None:
    from test_desktop_workspace_contract import _snapshot

    vault = tmp_path / "vault"
    story, _agent, _session_id = _seed_rich_vault(vault, "alpha")
    bdir = backup_directory(story, vault)
    bdir.mkdir(parents=True, exist_ok=True)
    for i in range(9):
        zp = bdir / f"auto-{i:02d}.zip"
        with zipfile.ZipFile(zp, "w") as archive:
            archive.writestr("manifest.json", "{}")
            archive.writestr("blob.bin", b"z" * 4096)
        os.utime(zp, (1_700_000_000 + i, 1_700_000_000 + i))

    app = main.create_app(_snapshot(tmp_path / "config", notes_dir=str(vault)))
    # Note: startup hook runs ensure_fresh_backup on the temp vault (creates 1 fresh auto backup
    # and prunes to DEFAULT_BACKUP_KEEP=7), so check stats against actual temp vault directory.
    expected_auto_before = len(list(bdir.glob("auto-*.zip")))
    with TestClient(app) as client:
        # Refresh expected count after startup hook ran on tmp_path vault only
        assert len(list(bdir.glob("auto-*.zip"))) <= DEFAULT_BACKUP_KEEP
        # Seed 2 extra auto zips so we can explicitly verify dry-run vs apply pruning via API
        for i in range(2):
            extra = bdir / f"auto-extra-{i}.zip"
            with zipfile.ZipFile(extra, "w") as archive:
                archive.writestr("manifest.json", "{}")
                archive.writestr("blob.bin", b"z" * 4096)
            os.utime(extra, (1_700_000_100 + i, 1_700_000_100 + i))
        expected_auto_before = len(list(bdir.glob("auto-*.zip")))
        assert expected_auto_before >= 8

        stats_res = client.get("/api/system/storage-stats", params={"project_id": "alpha"})
        assert stats_res.status_code == 200, stats_res.text
        stats = stats_res.json()
        assert stats["backups"]["auto_count"] == expected_auto_before
        assert stats["commits"]["total_count"] == 12
        assert stats["agent"]["delta_event_count"] == 3 * 15

        dry_res = client.post(
            "/api/system/storage-maintenance",
            json={"project_id": "alpha", "dry_run": True},
        )
        assert dry_res.status_code == 200, dry_res.text
        dry = dry_res.json()
        assert dry["dry_run"] is True
        # Dry run must not mutate backups or agent DB
        assert len(list(bdir.glob("auto-*.zip"))) == expected_auto_before
        assert inspect_vault_storage(vault, project_id="alpha")["agent"]["delta_event_count"] == 3 * 15

        apply_res = client.post(
            "/api/system/storage-maintenance",
            json={"project_id": "alpha", "dry_run": False, "vacuum": True},
        )
        assert apply_res.status_code == 200, apply_res.text
        applied = apply_res.json()
        assert applied["dry_run"] is False
        assert applied["after"]["backups"]["auto_count"] == 7
        assert applied["after"]["agent"]["delta_event_count"] == 0
        assert applied["reclaimed_bytes"] > 0


def test_compact_vault_cli_dry_run_and_apply(tmp_path: Path) -> None:
    vault = tmp_path / "cli_vault"
    story, _agent, _session_id = _seed_rich_vault(vault, "alpha")
    bdir = backup_directory(story, vault)
    bdir.mkdir(parents=True, exist_ok=True)
    for i in range(9):
        zp = bdir / f"auto-{i:02d}.zip"
        with zipfile.ZipFile(zp, "w") as archive:
            archive.writestr("manifest.json", "{}")
            archive.writestr("blob.bin", b"a" * 2048)
        os.utime(zp, (1_700_000_000 + i, 1_700_000_000 + i))

    dry_proc = run_python_child(
        ["scripts/compact_vault.py", "--vault", str(vault), "--dry-run", "--json"],
        timeout=60,
    )
    assert dry_proc.returncode == 0, dry_proc.stderr + dry_proc.stdout
    dry_report = json.loads(dry_proc.stdout)
    assert dry_report["dry_run"] is True
    assert len(list(bdir.glob("auto-*.zip"))) == 9

    apply_proc = run_python_child(
        [
            "scripts/compact_vault.py",
            "--vault",
            str(vault),
            "--apply",
            "--keep-backups",
            "5",
            "--json",
        ],
        timeout=60,
    )
    assert apply_proc.returncode == 0, apply_proc.stderr + apply_proc.stdout
    apply_report = json.loads(apply_proc.stdout)
    assert apply_report["dry_run"] is False
    assert apply_report["after"]["backups"]["auto_count"] == 5
    assert apply_report["after"]["agent"]["delta_event_count"] == 0
    assert apply_report["reclaimed_bytes"] > 0

    # Also smoke-check human-readable output mode
    summary_proc = run_python_child(
        ["scripts/compact_vault.py", "--vault", str(vault), "--dry-run"],
        timeout=60,
    )
    assert summary_proc.returncode == 0, summary_proc.stderr + summary_proc.stdout
    assert "MB" in summary_proc.stdout
