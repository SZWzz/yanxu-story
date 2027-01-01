"""T19 门禁：备份不许丢新字段、不许带走秘密、恢复出来的运行不许装成还活着。

三条都朝着「备份/恢复说的是同一件事」这个方向：清单里没记的表不等于丢不了，
包里少了一行也不等于没人发现。每条都配一个反方向的看守，免得把「能恢复」修成
「什么都恢复不了」。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import zipfile
from pathlib import Path

import pytest

from backend.agent_store import AGENT_SCHEMA_VERSION, AgentStore
from backend.ai import get_model_settings, update_model_settings
from backend.provider_credentials import _CONFIG_FILE_ENV
from backend.context_builder import build_context
from backend.story_documents import ChapterDocumentAdapter
from backend.story_jobs import DurableJobService, JobError
from backend.story_narrative import NarrativeError, NarrativeStore
from backend.story_review import ReviewService
from backend.story_backup import (
    BackupError,
    create_story_backup,
    restore_story_backup,
)
from backend.story_state import StoryStateStore

ARTIFACT_BODY = "夜色压下来，灯塔还在转。"
RESTORED_DB = Path(".storyide") / "story.sqlite3"


def _project(tmp_path: Path, project_id: str) -> StoryStateStore:
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id=project_id, name="恢复门禁")
    return StoryStateStore(tmp_path, project_id=project_id)


def _stage_artifact(store: StoryStateStore) -> tuple[AgentStore, str, str]:
    """One complete turn through the same calls the service makes."""

    agent = AgentStore(store)
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="req-gate", prompt="写一段")
    claimed = agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed is not None
    result = agent.finalize_success(
        attempt_id=claimed["id"],
        assistant_text=ARTIFACT_BODY,
        result_history=[],
        worker_id="worker",
        lease_token=claimed["lease_token"],
        artifact={"kind": "assistant_answer"},
    )
    return agent, session["id"], result["artifact"]["artifact_id"]


def _rewrite_zip(source: Path, target: Path, *, member: str, data: bytes) -> None:
    with zipfile.ZipFile(source) as reader, zipfile.ZipFile(target, "w") as writer:
        for name in reader.namelist():
            writer.writestr(name, data if name == member else reader.read(name))


def _manifest(artifact: Path) -> dict:
    with zipfile.ZipFile(artifact) as archive:
        return json.loads(archive.read("manifest.json"))


# ── 新字段不丢 ─────────────────────────────────────────────────────────────


def _outside_vault_credentials(monkeypatch, tmp_path: Path) -> None:
    """Point the credential store out of the vault, the way the default path does.

    The conftest default is ``tmp_path/agent/providers.json`` and these tests use
    ``tmp_path`` as the vault, so writing provider settings would otherwise trip the
    secret guard below — which is the guard working, not these tests' subject.
    """

    monkeypatch.setenv(_CONFIG_FILE_ENV, str(tmp_path.parent / f"{tmp_path.name}-credentials" / "providers.json"))


def test_the_manifest_names_every_table_the_current_code_fills(tmp_path, monkeypatch):
    """A count the manifest never took cannot be checked on restore."""

    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-counts")
    _stage_artifact(store)
    update_model_settings(store, provider="deepseek", model="deepseek-v4-flash")
    artifact = create_story_backup(store, tmp_path, tmp_path / "counts.zip")

    counts = _manifest(artifact)["counts"]
    assert counts["agent_v2_artifacts"] == 1
    # The author's provider choice is project state too; a restore that lost it would
    # report a healthy backup and the settings panel would come back as `offline`.
    assert counts["story_model_settings"] == 1


def test_story_engine_batch_manifest_survives_backup_restore_and_startup_recovery(tmp_path, monkeypatch):
    from backend.document_store import DocumentStore
    from backend.story_engine_recovery import (
        StoryEngineDocumentCoordinator,
        recover_story_engine_batches,
    )

    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "engine-batch-restore")
    notes = tmp_path / "engine-notes"
    notes.mkdir()
    (notes / "entities.md").write_text("before\n", encoding="utf-8")
    files = [{"path": "entities.md", "before": "before\n", "after": "after\n"}]
    coordinator = StoryEngineDocumentCoordinator(store, notes)
    manifest, bound_hash = coordinator._prepare_manifest(
        args_hash="engine-batch-backup-args",
        files=files,
        affected_records=["entity:alpha-person"],
    )
    commit = store.create_commit(message="备份中的聚合提交", author="author:test")
    manifest["database_committed"] = True
    manifest["database_result"] = {"commit_id": commit["id"]}
    journal = DocumentStore(store)
    journal.begin_story_engine_batch(
        "story-engine:backup-restore",
        args_hash=bound_hash,
        manifest=manifest,
    )
    journal.update_story_engine_batch(
        "story-engine:backup-restore",
        args_hash=bound_hash,
        expected_statuses=("running",),
        status="db_committed",
        manifest=manifest,
    )

    archive = create_story_backup(store, notes, tmp_path / "engine-batch.zip")
    counts = _manifest(archive)["counts"]
    assert counts["document_operations"] == 1
    restored_root = tmp_path / "engine-batch-restored"
    restore_story_backup(archive, restored_root, project_id="engine-batch-restore")

    restored_store = StoryStateStore(restored_root, project_id="engine-batch-restore")
    restored_journal = DocumentStore(restored_store)
    assert restored_journal.get_story_engine_batch("story-engine:backup-restore")["status"] == "db_committed"
    outcomes = recover_story_engine_batches(restored_store, restored_root)

    assert outcomes[0]["sync_status"] == "applied"
    assert len(restored_store.list_commits()) == 1
    assert restored_store.list_commits()[0]["id"] == commit["id"]
    assert (restored_root / "entities.md").read_text(encoding="utf-8") == "after\n"


def test_context_state_compression_revision_and_chunked_history_survive_backup_restore(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "context-backup")
    agent = AgentStore(store)
    session = agent.create_session(title="大上下文备份")
    turn = agent.create_turn(session["id"], request_id="req-context-backup", prompt="写作")
    attempt = agent.claim_attempt(turn["current_attempt_id"], worker_id="backup-test")
    assert attempt is not None
    agent.append_event(
        session["id"],
        turn_id=turn["id"],
        run_id=attempt["run_id"],
        attempt_id=attempt["id"],
        event_type="request_budget",
        status="accepted",
        payload={
            "model_request_id": "model-request-backup",
            "provider": "test-provider",
            "model": "test-large-window",
            "context_window": 1_000_000,
            "estimated_input_tokens": 75_000,
            "output_reserve": 16_000,
            "safety_reserve": 2_000,
            "measurement_source": "local_payload_counter",
            "measurement_algorithm": "context_token_estimator_v1",
        },
    )

    large_message = {"role": "tool", "content": "界" * 480_001, "tool_call_id": "call-backup"}
    appended = agent.append_transcript_entries(
        session["id"],
        [{"entry_id": "entry-backup-large", "message": large_message}],
        expected_head_revision=0,
    )
    snapshot = agent.create_transcript_snapshot(
        session["id"], expected_head_revision=appended["head_revision"]
    )
    history_fingerprint = agent.session_history_fingerprint(session["id"])
    agent.create_context_compression_operation(
        session["id"],
        operation_id="compression-backup",
        request_hash="backup-request",
        source_history_fingerprint=history_fingerprint,
        covered_history_fingerprint=history_fingerprint,
        scope_fingerprint="scope-backup",
        covered_message_count=1,
        expected_checkpoint_version=0,
    )
    agent.complete_context_compression("compression-backup", summary="恢复后仍可读的检查点")
    agent.confirm_context_compression(
        "compression-backup",
        expected_checkpoint_version=0,
        source_history_fingerprint=history_fingerprint,
        scope_fingerprint="scope-backup",
    )

    artifact = create_story_backup(store, tmp_path, tmp_path / "context-backup.zip")
    manifest = _manifest(artifact)
    assert manifest["agent_schema_version"] == AgentStore.get_agent_schema_version(store)
    assert manifest["counts"]["agent_v2_transcript_chunks"] > 0
    with zipfile.ZipFile(artifact) as archive:
        agent_bytes = archive.read("agent.sqlite3")
    assert hashlib.sha256(agent_bytes).hexdigest() == manifest["files"]["agent.sqlite3"]["sha256"]

    restored_root = tmp_path / "context-backup-restored"
    restore_story_backup(artifact, restored_root, project_id="context-backup")
    restored_store = StoryStateStore(restored_root, project_id="context-backup")
    restored_agent = AgentStore(restored_store)
    recovered = restored_agent.get_event_recovery_snapshot(session["id"])
    entries = restored_agent.list_transcript_entries(
        session["id"], limit=1, snapshot_id=snapshot["snapshot_id"]
    )

    assert recovered["timeline"]["context_state"]["model_request_id"] == "model-request-backup"
    assert recovered["timeline"]["context_state"]["used_input_tokens"] == 75_000
    assert restored_agent.get_transcript_snapshot(session["id"], snapshot["snapshot_id"]) == snapshot
    assert entries["entries"][0]["message"] == large_message
    assert entries["entries"][0]["payload_sha256"] == hashlib.sha256(
        json.dumps(large_message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert restored_agent.get_context_checkpoint(session["id"])["version"] == 1
    revisions = restored_agent.list_context_compression_revisions(session["id"])["items"]
    assert [revision["summary"] for revision in revisions] == ["恢复后仍可读的检查点"]


def test_sqlite_members_are_standalone_without_wal_sidecars(tmp_path, monkeypatch):
    from contextlib import closing

    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "portable-zip")
    agent = AgentStore(store)
    session = agent.create_session(title="最后送达的会话")
    with closing(sqlite3.connect(store.agent_db_path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        with writer:
            writer.execute("UPDATE agent_v2_sessions SET title=? WHERE id=?", ("仅在日志的标题", session["id"]))
        artifact = create_story_backup(store, tmp_path, tmp_path / "portable.zip")
        assert writer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        with zipfile.ZipFile(artifact) as archive:
            for name in ("story.sqlite3", "agent.sqlite3", "knowledge.sqlite3"):
                database = tmp_path / name
                database.write_bytes(archive.read(name))
                with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as reader:
                    assert reader.execute("PRAGMA journal_mode").fetchone()[0] == "delete", name
                    assert reader.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                    if name == "agent.sqlite3":
                        title = reader.execute("SELECT title FROM agent_v2_sessions WHERE id=?", (session["id"],)).fetchone()
                        assert title == ("仅在日志的标题",)
                assert not Path(f"{database}-wal").exists()
                assert not Path(f"{database}-shm").exists()


def test_pre_context_state_agent_backup_migrates_on_restore_and_reopen(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "legacy-agent-backup")
    agent = AgentStore(store)
    session = agent.create_session(title="旧版 Agent 备份")
    artifact = create_story_backup(store, tmp_path, tmp_path / "current.zip")

    with zipfile.ZipFile(artifact) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    agent_snapshot = tmp_path / "agent-v20.sqlite3"
    agent_snapshot.write_bytes(members["agent.sqlite3"])
    with sqlite3.connect(agent_snapshot) as connection:
        connection.execute("DROP INDEX idx_agent_v2_context_compressions_retry_source")
        connection.execute("ALTER TABLE agent_v2_context_compressions DROP COLUMN retry_of_operation_id")
        connection.execute("ALTER TABLE agent_v2_event_state DROP COLUMN context_state_json")
        # v23 才有的表也要跟着拿掉：一份 v20 的备份里不可能有它，留着会让
        # 「版本说 20、形状却是 23」这种自相矛盾的库被当成合法输入（preflight 会拒绝它）。
        connection.execute("DROP TABLE agent_v2_child_runs")
        # v24 的溯源列也要拿掉：一份 v20 的备份里不可能有它们（理由同上面那张表）。
        segment_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_draft_segments")'
            ).fetchall()
        }
        for column in ("turn_id", "attempt_id", "operation_id"):
            if column in segment_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_draft_segments DROP COLUMN {column}"
                )
        draft_columns = {
            str(row[1])
            for row in connection.execute(
                'PRAGMA table_info("agent_v2_chapter_drafts")'
            ).fetchall()
        }
        # 先拆掉依赖这一列的索引，否则 SQLite 会拒绝 DROP COLUMN
        # （error in index idx_agent_v2_chapter_drafts_task after drop column）。
        connection.execute("DROP INDEX IF EXISTS idx_agent_v2_chapter_drafts_task")
        for column in ("writing_task_id", "draft_version"):
            if column in draft_columns:
                connection.execute(
                    f"ALTER TABLE agent_v2_chapter_drafts DROP COLUMN {column}"
                )
        connection.execute("UPDATE agent_v2_schema_meta SET schema_version = 20 WHERE id = 1")
    members["agent.sqlite3"] = agent_snapshot.read_bytes()
    manifest = json.loads(members["manifest.json"])
    manifest["agent_schema_version"] = 20
    manifest["files"]["agent.sqlite3"] = {
        "sha256": hashlib.sha256(members["agent.sqlite3"]).hexdigest(),
        "size": len(members["agent.sqlite3"]),
    }
    members["manifest.json"] = json.dumps(
        manifest, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    legacy_archive = tmp_path / "legacy-v20.zip"
    with zipfile.ZipFile(legacy_archive, "w") as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)

    restored_root = tmp_path / "legacy-agent-restored"
    restore_story_backup(legacy_archive, restored_root, project_id="legacy-agent-backup")
    restored_store = StoryStateStore(restored_root, project_id="legacy-agent-backup")
    migrated = AgentStore(restored_store)
    assert AgentStore.get_agent_schema_version(restored_store) == AGENT_SCHEMA_VERSION
    assert migrated.get_session(session["id"])["id"] == session["id"]

    reopened = AgentStore(StoryStateStore(restored_root, project_id="legacy-agent-backup"))
    assert AgentStore.get_agent_schema_version(reopened.story_store) == AGENT_SCHEMA_VERSION
    assert reopened.get_session(session["id"])["id"] == session["id"]


def test_the_author_provider_choice_comes_back_from_the_archive(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-settings")
    update_model_settings(store, provider="glm", model="glm-5.2")
    artifact = create_story_backup(store, tmp_path, tmp_path / "settings.zip")

    restored = tmp_path / "restored-settings"
    restore_story_backup(artifact, restored, project_id="gate-settings")

    settings = get_model_settings(StoryStateStore(restored, project_id="gate-settings"))
    assert settings["provider"] == "glm"
    assert settings["model"] == "glm-5.2"


def test_project_archive_keeps_global_provider_choice_but_never_the_provider_secret(tmp_path, monkeypatch):
    secret = "sk-project-backup-must-not-contain-this"
    credentials = tmp_path.parent / f"{tmp_path.name}-external-credentials" / "providers.json"
    monkeypatch.setenv(_CONFIG_FILE_ENV, str(credentials))
    store = _project(tmp_path, "gate-secret-separation")
    update_model_settings(
        store,
        provider="deepseek",
        model="deepseek-v4-flash",
        api_key=secret,
    )

    artifact = create_story_backup(store, tmp_path, tmp_path / "secret-separation.zip")

    with zipfile.ZipFile(artifact) as archive:
        payloads = {name: archive.read(name) for name in archive.namelist()}
        manifest = json.loads(payloads["manifest.json"])
    assert all(secret.encode("utf-8") not in payload for payload in payloads.values())
    assert str(credentials).encode("utf-8") not in payloads["story.sqlite3"]
    assert manifest["counts"]["story_model_settings"] == 1
    assert not any("providers.json" in name for name in payloads)


def test_a_deletable_counts_line_is_not_a_deletable_claim(tmp_path):
    """Deleting a count without deleting the manifest's claim that it counted must fail."""

    store = _project(tmp_path, "gate-claim")
    _stage_artifact(store)
    artifact = create_story_backup(store, tmp_path, tmp_path / "claim.zip")

    manifest = _manifest(artifact)
    assert manifest["counted_tables"] == sorted(manifest["counts"])
    dropped = manifest["counts"].pop("agent_v2_artifacts")
    assert dropped == 1
    forged = tmp_path / "edited.zip"
    _rewrite_zip(artifact, forged, member="manifest.json", data=json.dumps(manifest).encode("utf-8"))

    with pytest.raises(BackupError) as refused:
        restore_story_backup(forged, tmp_path / "restored-claim", project_id="gate-claim")
    assert "counts do not match" in str(refused.value)


def test_a_backup_taken_before_artifacts_were_counted_still_restores_them(tmp_path):
    """「新字段不丢」的真形状：清单没记这一表，包里的那一行仍然必须回到磁盘上。

    A backup taken between T15 and T19 carries artifact rows while its manifest says
    nothing about the table — and honestly says nothing, because that program had no
    ``counted_tables`` field to omit. Refusing such a backup over a missing counter is
    the failure mode T09 already ruled unacceptable ("旧备份恢复不了").
    """

    store = _project(tmp_path, "gate-old")
    agent, session_id, artifact_id = _stage_artifact(store)
    artifact = create_story_backup(store, tmp_path, tmp_path / "old.zip")

    legacy = tmp_path / "pre-t19.zip"
    manifest = _manifest(artifact)
    dropped = manifest["counts"].pop("agent_v2_artifacts")
    # Guard the premise: the archive really did carry the row we are about to test.
    assert dropped == 1
    manifest["counted_tables"].remove("agent_v2_artifacts")
    payload = json.dumps(manifest).encode("utf-8")
    _rewrite_zip(artifact, legacy, member="manifest.json", data=payload)

    restored = tmp_path / "restored-old"
    report = restore_story_backup(legacy, restored, project_id="gate-old")

    row = AgentStore(StoryStateStore(restored, project_id="gate-old")).get_artifact(
        artifact_id, session_id=session_id
    )
    assert row["content"] == ARTIFACT_BODY
    assert row["content_sha256"] == hashlib.sha256(ARTIFACT_BODY.encode("utf-8")).hexdigest()
    assert report["counts"]["agent_v2_artifacts"] == 1


def test_backup_and_restore_carry_only_the_requested_projects_knowledge_database(tmp_path, monkeypatch):
    from backend.story_rag_index_repository import RagIndexRepository

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha = _project(tmp_path, "knowledge-alpha")
    beta_catalog = StoryStateStore(tmp_path, project_id="default")
    beta_catalog.create_project(project_id="knowledge-beta", name="另一项目")
    beta = StoryStateStore(tmp_path, project_id="knowledge-beta")

    for store, generation in ((alpha, "alpha-generation"), (beta, "beta-generation")):
        repository = RagIndexRepository(store)
        repository.ensure_schema()
        repository.begin_generation(
            generation_id=generation,
            root_key=f"root-{store.project_id}",
            config_id="config-v1",
            space_id="space-v1",
            dimensions=4,
            expected_revision=0,
        )

    archive_path = create_story_backup(alpha, tmp_path, tmp_path / "knowledge.zip")
    manifest = _manifest(archive_path)
    assert manifest["backup_format_version"] == 4
    assert "knowledge.sqlite3" in manifest["files"]
    with zipfile.ZipFile(archive_path) as archive:
        assert "knowledge.sqlite3" in archive.namelist()
        knowledge_bytes = archive.read("knowledge.sqlite3")
    extracted = tmp_path / "knowledge-snapshot.sqlite3"
    extracted.write_bytes(knowledge_bytes)
    connection = sqlite3.connect(extracted)
    try:
        project_ids = {
            row[0]
            for row in connection.execute("SELECT project_id FROM story_rag_index_heads")
        }
    finally:
        connection.close()
    assert project_ids == {"knowledge-alpha"}

    restored_root = tmp_path / "knowledge-restored"
    restore_story_backup(archive_path, restored_root, project_id="knowledge-alpha")
    restored = StoryStateStore(restored_root, project_id="knowledge-alpha")
    connection = sqlite3.connect(restored.knowledge_db_path)
    try:
        assert connection.execute(
            "SELECT active_generation, building_generation FROM story_rag_index_heads WHERE project_id = ?",
            ("knowledge-alpha",),
        ).fetchone() == (None, "alpha-generation")
        assert connection.execute(
            "SELECT count(*) FROM story_rag_index_heads WHERE project_id = 'knowledge-beta'"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_restore_refuses_an_archive_whose_database_lost_the_artifact_row(tmp_path):
    """The other half: rows the manifest promised and the database lacks stay refused."""

    store = _project(tmp_path, "gate-loss")
    _stage_artifact(store)
    artifact = create_story_backup(store, tmp_path, tmp_path / "loss.zip")

    database = tmp_path / "lossy-agent.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        original = archive.read("agent.sqlite3")
        database.write_bytes(original)
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("DELETE FROM agent_v2_artifacts")
    connection.commit()
    # Close it: a WAL left open means the main file has not been rewritten yet, and a
    # "tampered" archive that is byte-identical to the original proves nothing.
    connection.close()
    tampered_bytes = database.read_bytes()
    assert tampered_bytes != original
    # A "lossy archive" has to be internally consistent, or this only proves the
    # checksum gate works: re-sign the member so the manifest still promises one
    # artifact row while the database inside the zip has none.
    manifest = _manifest(artifact)
    assert manifest["counts"]["agent_v2_artifacts"] == 1
    manifest["files"]["agent.sqlite3"] = {
        "sha256": hashlib.sha256(tampered_bytes).hexdigest(),
        "size": len(tampered_bytes),
    }
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(artifact) as reader, zipfile.ZipFile(tampered, "w") as writer:
        for name in reader.namelist():
            if name == "agent.sqlite3":
                writer.writestr(name, tampered_bytes)
            elif name == "manifest.json":
                writer.writestr(name, json.dumps(manifest).encode("utf-8"))
            else:
                writer.writestr(name, reader.read(name))

    with pytest.raises(BackupError) as refused:
        restore_story_backup(tampered, tmp_path / "restored-loss", project_id="gate-loss")
    assert "counts do not match" in str(refused.value)


# ── 秘密不进备份 ───────────────────────────────────────────────────────────


def test_a_credential_file_inside_the_vault_refuses_the_backup(tmp_path, monkeypatch):
    """打包只认「notes 树里的文件都是正文」，所以秘密进来了必须当场拒绝。

    The default credential path is outside the vault; an operator who points it inside
    would otherwise get an archive that carries the key file and its Fernet sibling.
    Refusing is the only option that cannot lose author data quietly.
    """

    store = _project(tmp_path, "gate-secret")
    credentials = tmp_path / "agent" / "providers.json"
    credentials.parent.mkdir(parents=True, exist_ok=True)
    credentials.write_text(
        json.dumps({"providers": {"deepseek": {"api_key": "sk-live-secret"}}}), encoding="utf-8"
    )
    key_file = credentials.with_name("providers.key")
    key_file.write_text("fernet-key-material", encoding="utf-8")
    monkeypatch.setenv(_CONFIG_FILE_ENV, str(credentials))

    destination = tmp_path / "secret.zip"
    with pytest.raises(BackupError) as refused:
        create_story_backup(store, tmp_path, destination)
    assert _CONFIG_FILE_ENV in str(refused.value)
    assert not destination.exists()


def test_a_vault_without_credentials_backs_up_unchanged(tmp_path, monkeypatch):
    """The guard must not become a reason the author cannot back up their work."""

    store = _project(tmp_path, "gate-clean")
    _stage_artifact(store)
    monkeypatch.setenv(_CONFIG_FILE_ENV, str(tmp_path.parent / "outside-vault" / "providers.json"))

    artifact = create_story_backup(store, tmp_path, tmp_path / "clean.zip")

    names = set(zipfile.ZipFile(artifact).namelist())
    assert "story.sqlite3" in names
    assert _manifest(artifact)["counts"]["agent_v2_artifacts"] == 1


def test_the_engine_directory_never_enters_the_archive(tmp_path):
    """Unreferenced engine files, trash and the live database stay outside the archive."""

    store = _project(tmp_path, "gate-engine")
    deliveries = tmp_path / ".storyide" / "deliveries" / "gate-engine"
    deliveries.mkdir(parents=True, exist_ok=True)
    (deliveries / "delivery_1.md").write_text("交付正文", encoding="utf-8")

    artifact = create_story_backup(store, tmp_path, tmp_path / "engine.zip")

    names = set(zipfile.ZipFile(artifact).namelist())
    assert not any(".storyide" in name or "delivery_1.md" in name for name in names)


def test_a_backup_snapshot_is_a_self_contained_file(tmp_path, monkeypatch):
    """The archived database must be complete on its own, without a WAL beside it.

    Only ``story.sqlite3`` goes into the ZIP. If the snapshot's newest frames are still
    sitting in a sidecar when the file is moved into place, that sidecar is named for a
    path that no longer exists and the archive silently predates the author's work.
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-standalone")
    store.create_entity(kind="character", name="最近写的人物", summary="最后一次提交")

    snapshot = tmp_path / "snap.sqlite3"
    store.backup_to(snapshot)

    assert [path.name for path in tmp_path.glob("snap.sqlite3-*")] == []
    artifact = create_story_backup(store, tmp_path, tmp_path / "standalone.zip")
    inner_dir = tmp_path / "extracted"
    inner_dir.mkdir()
    with zipfile.ZipFile(artifact) as archive:
        (inner_dir / "story.sqlite3").write_bytes(archive.read("story.sqlite3"))
    # Extracted into a directory of its own, so there is no sidecar it could lean on:
    # what this file answers with is what the archive actually preserved.
    with sqlite3.connect(inner_dir / "story.sqlite3") as connection:
        rows = connection.execute("SELECT name FROM entities WHERE project_id = 'gate-standalone'").fetchall()
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
    assert ("最近写的人物",) in rows
    assert integrity == "ok"




# ── 一个项目的包必须只是这个项目 ──────────────────────────────────────────


def _two_projects(tmp_path: Path) -> tuple[StoryStateStore, StoryStateStore, Path]:
    catalog = StoryStateStore(tmp_path, project_id="default")
    catalog.get_project()
    catalog.create_project(project_id="alpha", name="甲")
    catalog.create_project(project_id="beta", name="乙")
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    return alpha, beta, tmp_path / ".storyide" / "projects" / "alpha" / "notes"


def test_a_project_backup_carries_no_rows_from_another_project(tmp_path, monkeypatch):
    """一个 vault 里所有项目共用一个 sqlite 文件，整库快照因此会带走别人的稿子。

    The backup is handed around as *this* project's data, so another project's rows are
    a leak rather than a convenience — and restoring the archive would republish them.
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, notes = _two_projects(tmp_path)
    alpha.create_entity(kind="character", name="甲的人物", summary="只在甲的包里")
    beta.create_entity(kind="character", name="乙的人物", summary="乙的秘密")
    AgentStore(beta).create_session()
    beta_adapter = ChapterDocumentAdapter(tmp_path, beta)
    beta_adapter.create(
        note_path="beta-delivery.md",
        title="乙项目交付",
        content="乙项目交付专属字节，不得进入甲的包。",
        status="completed",
    )
    beta_delivery = NarrativeStore(beta, notes_root=tmp_path).create_delivery(
        title="乙项目私有交付"
    )
    notes.mkdir(parents=True, exist_ok=True)
    (notes / "a.md").write_text("# 甲\n", encoding="utf-8")

    artifact = create_story_backup(alpha, notes, tmp_path / "alpha.zip")

    inner = tmp_path / "inner.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        assert set(archive.namelist()) == {
            "manifest.json", "story.sqlite3", "agent.sqlite3", "knowledge.sqlite3", "documents/a.md"
        }
        assert Path(beta_delivery["artifact_path"]).is_file()
        inner.write_bytes(archive.read("story.sqlite3"))
        inner_agent = tmp_path / "inner-agent.sqlite3"
        inner_agent.write_bytes(archive.read("agent.sqlite3"))
        leaked = [
            name
            for name in archive.namelist()
            if "乙的秘密" in archive.read(name).decode("utf-8", "ignore")
        ]
    with sqlite3.connect(inner) as connection:
        owners = {row[0] for row in connection.execute("SELECT DISTINCT project_id FROM entities").fetchall()}
        projects = {row[0] for row in connection.execute("SELECT id FROM projects").fetchall()}
    with sqlite3.connect(inner_agent) as connection:
        agent_sessions = connection.execute("SELECT COUNT(*) FROM agent_v2_sessions").fetchone()[0]
    assert owners == {"alpha"}
    assert projects == {"alpha"}
    assert agent_sessions == 0


def test_a_project_backup_carries_no_checkpoint_from_another_project(tmp_path, monkeypatch):
    """新表也要按 `project_id` 裁剪：全库快照之后，能「忘了带上新表」的只剩
    `_scope_agent_snapshot` 这一步。别的项目的暂停恢复事实不许混进这份备份档。
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, notes = _two_projects(tmp_path)
    beta_agent = AgentStore(beta)
    session = beta_agent.create_session()
    turn = beta_agent.create_turn(session["id"], request_id="req-cp", prompt="乙的暂停")
    attempt = beta_agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    beta_agent.save_checkpoint(
        {
            "engine_id": "storyide-agent-core",
            "schema_version": 1,
            "outcome_status": "suspended",
            "payload": {
                "run_id": attempt["run_id"],
                "detail": "乙项目停在这里",
                "side_effect_evidence": {},
                "messages": [],
                "tool_calls": [],
                "executed_tool_call_ids": [],
                "unexecuted_tool_call_ids": [],
                "pending_interactions": [],
                "config_fingerprint": "",
                "tools_fingerprint": "",
                "instructions_fingerprint": "",
                "policy_fingerprint": "",
            },
        },
        session_id=session["id"],
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        run_id=attempt["run_id"],
    )
    notes.mkdir(parents=True, exist_ok=True)

    artifact = create_story_backup(alpha, notes, tmp_path / "alpha-cp.zip")

    inner_agent = tmp_path / "inner-agent-cp.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        inner_agent.write_bytes(archive.read("agent.sqlite3"))
    with sqlite3.connect(inner_agent) as connection:
        leaked = connection.execute(
            "SELECT project_id, turn_id FROM agent_v2_checkpoints"
        ).fetchall()
    assert leaked == [], f"别的项目的 checkpoint 进了这份备份：{leaked}"


def _staged_pending_approval(store: StoryStateStore) -> tuple[AgentStore, dict, dict]:
    """把一个「等作者批准」的回合按产品形状落库（interaction + 投影 + checkpoint 同事务）。"""

    agent = AgentStore(store)
    session = agent.create_session(authorization_mode="ask")
    turn = agent.create_turn(session["id"], request_id="req-pending", prompt="请写入")
    attempt = agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert attempt is not None
    agent.persist_deferred_interaction(
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        pending={
            "kind": "approval",
            "items": [
                {
                    "kind": "approval",
                    "tool_name": "write_file",
                    "tool_call_id": "call-write",
                    "args": {"path": "out.md", "content": "新的一版。"},
                    "preview": {"operation_id": "op-pending"},
                }
            ],
        },
        result_history=[],
        checkpoint={
            "engine_id": "storyide-agent-core",
            "schema_version": 1,
            "outcome_status": "suspended",
            "payload": {
                "run_id": attempt["run_id"],
                "detail": "等作者批准",
                "side_effect_evidence": {},
                "messages": [],
                "tool_calls": [],
                "executed_tool_call_ids": [],
                "unexecuted_tool_call_ids": ["call-write"],
                "pending_interactions": [],
                "config_fingerprint": "",
                "tools_fingerprint": "",
                "instructions_fingerprint": "",
                "policy_fingerprint": "",
            },
        },
        worker_id="worker",
        lease_token=attempt["lease_token"],
    )
    return agent, session, turn


def test_a_pending_approval_survives_backup_and_restore(tmp_path, monkeypatch):
    """待审不是“内存里的等待”：备份→恢复→重开之后，还得是一张真的待审卡。

    这一格量的是 AC39 的「备份恢复不丢待审」：如果待审批的 interaction 或它对应的
    checkpoint 只在内存/投影里，恢复后的库就会变成「作者看不到卡、也没法续跑」。
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, _beta, notes = _two_projects(tmp_path)
    agent, _session, turn = _staged_pending_approval(alpha)
    assert [item["tool_call_id"] for item in agent.list_interactions(turn["id"], include_resolved=False)] == [
        "call-write"
    ]
    notes.mkdir(parents=True, exist_ok=True)

    artifact = create_story_backup(alpha, notes, tmp_path / "pending.zip")
    restored_root = tmp_path / "restored-pending"
    restore_story_backup(artifact, restored_root, project_id="alpha")

    reopened = AgentStore(StoryStateStore(restored_root, project_id="alpha"))
    survived = reopened.list_interactions(turn["id"], include_resolved=False)
    assert [item["tool_call_id"] for item in survived] == ["call-write"], survived
    assert survived[0]["status"] == "pending", survived[0]
    checkpoint = reopened.load_checkpoint_record(turn["id"])
    assert checkpoint is not None, "恢复后没有可续跑的 checkpoint"
    assert checkpoint["engine_id"] == "storyide-agent-core"


def test_deleting_one_project_removes_only_its_pending_approval(tmp_path, monkeypatch):
    """删项目要带走自己的待审，但不能碰别的项目的待审（AC39 的项目删除那一族）。"""

    from backend.agent_database import delete_agent_project_rows

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, _notes = _two_projects(tmp_path)
    _alpha_agent, _session, alpha_turn = _staged_pending_approval(alpha)
    beta_agent, _beta_session, beta_turn = _staged_pending_approval(beta)

    delete_agent_project_rows(alpha.agent_db_path, "alpha")

    assert AgentStore(alpha).list_interactions(alpha_turn["id"], include_resolved=False) == []
    kept = beta_agent.list_interactions(beta_turn["id"], include_resolved=False)
    assert [item["tool_call_id"] for item in kept] == ["call-write"], kept
    assert kept[0]["status"] == "pending"


def test_the_manifest_counts_describe_the_archive_not_the_live_vault(tmp_path, monkeypatch):
    """The numbers are the restore's only description of what the package holds."""

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, notes = _two_projects(tmp_path)
    alpha.create_entity(kind="character", name="甲的人物", summary="甲")
    beta.create_entity(kind="character", name="乙的人物", summary="乙")
    beta.create_chapter(title="乙的章节", note_path="章节/乙.md")

    artifact = create_story_backup(alpha, notes, tmp_path / "twin.zip")

    inner = tmp_path / "inner2.sqlite3"
    with zipfile.ZipFile(artifact) as archive:
        inner.write_bytes(archive.read("story.sqlite3"))
        inner_agent = tmp_path / "inner2-agent.sqlite3"
        inner_agent.write_bytes(archive.read("agent.sqlite3"))
        inner_knowledge = tmp_path / "inner2-knowledge.sqlite3"
        inner_knowledge.write_bytes(archive.read("knowledge.sqlite3"))
        counts = json.loads(archive.read("manifest.json"))["counts"]
    for table, promised in counts.items():
        database = (
            inner_agent if table.startswith(("agent_", "agent_v2_"))
            else inner_knowledge if (
                table.startswith("story_rag_index_")
                or table in {"story_rag_chunks", "knowledge_store_migrations"}
            )
            else inner
        )
        with sqlite3.connect(database) as connection:
            actual = connection.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE project_id IN (?, ?)',
                ("alpha", "__global__"),
            ).fetchone()[0]
        assert actual == promised, table


def test_a_restored_project_sees_only_its_own_data(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, beta, notes = _two_projects(tmp_path)
    alpha.create_entity(kind="character", name="甲的人物", summary="甲")
    beta.create_entity(kind="character", name="乙的人物", summary="乙")
    artifact = create_story_backup(alpha, notes, tmp_path / "solo.zip")

    restored = tmp_path / "restored-solo"
    restore_story_backup(artifact, restored, project_id="alpha")

    store = StoryStateStore(restored, project_id="alpha")
    assert store.get_project()["id"] == "alpha"
    assert [row["name"] for row in store.list_entities()] == ["甲的人物"]




# ── 未知运行不盲重放 ───────────────────────────────────────────────────────


def test_a_restored_project_does_not_present_an_interrupted_run_as_still_running(tmp_path):
    """A lease copied out of a backup belongs to a process that no longer exists.

    ``recover_incomplete_turns`` only converges runs whose lease already expired, so
    restoring a project mid-run leaves a turn that reads as live — and an archivable
    session refuses to archive while it is. ``story_jobs`` is sanitized on restore for
    the same reason; the Agent v2 tables were the gap.
    """

    store = _project(tmp_path, "gate-live")
    agent = AgentStore(store)
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="req-live", prompt="写一段")
    claimed = agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    assert claimed["status"] == "running"

    artifact = create_story_backup(store, tmp_path, tmp_path / "live.zip")
    restored = tmp_path / "restored-live"
    restore_story_backup(artifact, restored, project_id="gate-live")

    restored_store = StoryStateStore(restored, project_id="gate-live")
    with sqlite3.connect(restored_store.agent_db_path) as connection:
        running_turns = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_turns WHERE project_id = ? AND status = 'running'",
            ("gate-live",),
        ).fetchone()[0]
        live_leases = connection.execute(
            "SELECT COUNT(*) FROM agent_v2_attempts"
            " WHERE project_id = ? AND status = 'running' AND lease_expires_at > datetime('now')",
            ("gate-live",),
        ).fetchone()[0]
    assert running_turns == 0
    assert live_leases == 0


def test_a_restored_run_is_not_retried_on_its_own(tmp_path):
    """Nothing replays the unknown run: it must be reported, not resumed."""

    store = _project(tmp_path, "gate-replay")
    agent = AgentStore(store)
    session = agent.create_session()
    turn = agent.create_turn(session["id"], request_id="req-replay", prompt="写一段")
    claimed = agent.claim_attempt(turn["current_attempt_id"], worker_id="worker")

    artifact = create_story_backup(store, tmp_path, tmp_path / "replay.zip")
    restored = tmp_path / "restored-replay"
    restore_story_backup(artifact, restored, project_id="gate-replay")

    restored_agent = AgentStore(StoryStateStore(restored, project_id="gate-replay"))
    # A restored attempt is neither claimable nor re-queued: the author decides.
    assert restored_agent.claim_attempt(claimed["id"], worker_id="another") is None
    row = restored_agent.get_turn(turn["id"])
    assert row["status"] == "outcome_unknown"
    assert row["error_code"] == "recovery_required"


def test_a_restored_project_answers_the_position_queries_it_was_backed_up_with(tmp_path, monkeypatch):
    """K07 的最后一跳：ZIP → 恢复到新目录 → 恢复出来的项目当场能用 K03 那几张新表。

    归档侧（从副本直接读 SQL）早有证据；**发布侧**在 Windows 上一直走不到 ——
    最终目录改名那步停在 WinError 5（根因见 DEV-20260926-016），所以
    "新表端到端恢复"这句话此前不能在本机说。这一条把它写成判据，并且只用
    产品自己的读法问（位置、先后/因果边、关系阶段、事件、故事线节点），
    不去手扒 SQL —— 扒得到 SQL 不等于答得回来。
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    alpha, _beta, notes = _two_projects(tmp_path)
    chapter = alpha.create_chapter(note_path="章节/0001.md", title="第1章", status="completed")
    first = alpha.create_position(label="第1章·灯灭", ordinal=10, chapter_id=chapter["id"])
    second = alpha.create_position(label="第2章·开舱", ordinal=20)
    alpha.add_position_precedence(before_position_id=first["id"], after_position_id=second["id"])
    alpha.add_position_cause(source_position_id=first["id"], target_position_id=second["id"], note="灯灭迫使开舱")
    left = alpha.create_entity(kind="faction", name="潮线帮")["id"]
    right = alpha.create_entity(kind="faction", name="盐帮")["id"]
    relationship = alpha.create_relationship(
        source_entity_id=left, target_entity_id=right, relation_type="allied_with", status="active"
    )
    alpha.add_relationship_episode(
        relationship["id"], status="ended", start_position_id=first["id"], end_position_id=second["id"]
    )
    event = alpha.create_event(title="账簿被翻出", position_id=second["id"])
    thread = alpha.create_thread(title="盐债线")
    plant = alpha.add_thread_node(thread["id"], stage="plant", position_id=first["id"])
    payoff = alpha.add_thread_node(thread["id"], stage="payoff", event_id=event["id"], position_id=second["id"])

    artifact = create_story_backup(alpha, notes, tmp_path / "positions.zip")
    # 先记下打包前产品自己怎么答（`end_position_id` 是**排他**的：到第二幕那一点关系已经结束，
    # 所以 at=second 答 unknown 是对的语义，不是丢数据）。恢复后必须答得一模一样。
    before_covered = alpha.relationship_episode_at(relationship["id"], at_position_id=first["id"])
    before_gap = alpha.relationship_episode_at(relationship["id"], at_position_id=second["id"])
    restored = tmp_path / "restored-positions"
    restore_story_backup(artifact, restored, project_id="alpha")

    reopened = StoryStateStore(restored, project_id="alpha")
    assert [item["label"] for item in reopened.list_positions()] == ["第1章·灯灭", "第2章·开舱"], (
        "位置表回来了但顺序/内容不对：恢复后的导航面会讲成另一个故事"
    )
    order = reopened.position_order(first["id"])
    assert [item["id"] for item in order["causes"]] == [second["id"]], "因果边没跟过来（它与先后边分开存）"
    assert [item["id"] for item in order["after"]] == [second["id"]], "先后边没跟过来"
    assert reopened.relationship_episode_at(relationship["id"], at_position_id=first["id"]) == before_covered
    assert reopened.relationship_episode_at(relationship["id"], at_position_id=second["id"]) == before_gap
    assert before_covered["status"] == "ended", "夹具没造出被覆盖的那一段，上面两条相等就是空断言"
    assert reopened.get_event(event["id"])["title"] == "账簿被翻出"
    assert reopened.get_thread(thread["id"])["title"] == "盐债线"
    for node_id, stage in ((plant["id"], "plant"), (payoff["id"], "payoff")):
        node = reopened.get_thread_node(node_id)
        assert node is not None and node["stage"] == stage, f"故事线节点没跟着恢复：{node_id} / {stage}"


def test_backup_restore_keeps_k07_artifacts_readable_in_the_new_vault(tmp_path, monkeypatch):
    """K07 新增的叙事、审计与交付状态要在新目录通过产品读法完整回来。

    `.storyide` 整棵树不进普通文档包，但交付文件是不可变历史输出；仅恢复数据库行会
    留下一条仍指向旧 vault 的绝对路径，迁移到另一台机器后就成了坏链接。
    """

    _outside_vault_credentials(monkeypatch, tmp_path)
    project_id = "gate-k07-artifacts"
    store = _project(tmp_path, project_id)
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path="chapters/opening.md",
        title="灯塔来信",
        content="顾宁在灯塔里找到一封信。",
        status="completed",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    cards = narrative.create_card_set(chapter_id=chapter["id"], count=2, seed=7)
    selected = narrative.select_card(cards["card_set"]["id"], cards["cards"][0]["id"])

    draft_context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    draft_run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        card_set_id=selected["card_set"]["id"],
        selected_card_id=selected["card_set"]["selected_card_id"],
        context_manifest=draft_context,
    )
    jobs = DurableJobService(store)
    draft_job, draft_lease = jobs.claim(worker_id="backup-test", job_id=draft_run["job_id"])
    assert draft_job is not None
    jobs.finish(draft_job["id"], draft_lease, result={"text": "stub draft result"})
    narrative.sync_run(draft_run["id"])
    draft = narrative.stage_draft_candidate(
        draft_run["id"], title="灯塔来信·候选", content="信纸背面还有一行字。"
    )

    setting_context = build_context(
        tmp_path,
        store,
        scene="relationship_analysis",
        chapter_id=None,
        scope="project",
    )
    setting_run = narrative.create_run(kind="setting", chapter_id="", context_manifest=setting_context)
    setting_job, setting_lease = jobs.claim(worker_id="backup-test", job_id=setting_run["job_id"])
    assert setting_job is not None
    jobs.finish(
        setting_job["id"],
        setting_lease,
        result={"output": {"candidates": [
            {"kind": "entity", "payload": {"kind": "character", "name": "顾宁的姐姐"}}
        ]}},
    )
    narrative.sync_run(setting_run["id"])
    setting = narrative.stage_setting_candidates(setting_run["id"])["candidates"][0]

    review = ReviewService(store, notes_root=tmp_path)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )
    finding = review.add_finding(
        audit_id=audit["id"],
        rule_id="backup.roundtrip",
        severity="warning",
        message="恢复后仍可定位这条审计证据。",
        source={"chapter_id": chapter["id"]},
    )
    delivery = narrative.create_delivery(format="markdown", title="灯塔来信·历史交付")
    delivery_bytes = Path(delivery["artifact_path"]).read_bytes()

    archive = create_story_backup(store, tmp_path, tmp_path / "k07-artifacts.zip")
    manifest = _manifest(archive)
    assert {
        "card_sets",
        "story_cards",
        "narrative_runs",
        "draft_candidates",
        "setting_candidates",
        "story_audits",
        "story_findings",
        "delivery_artifacts",
    } <= set(manifest["counted_tables"])

    # Simulate restoring elsewhere: the source vault's engine directory is unavailable.
    shutil.rmtree(tmp_path / ".storyide" / "deliveries" / project_id)
    restored = tmp_path / "restored-k07-artifacts"
    restore_story_backup(archive, restored, project_id=project_id)

    reopened = StoryStateStore(restored, project_id=project_id)
    restored_narrative = NarrativeStore(reopened, notes_root=restored)
    restored_review = ReviewService(reopened, notes_root=restored)
    restored_cards = restored_narrative.get_card_set(cards["card_set"]["id"])
    assert restored_cards["card_set"]["selected_card_id"] == selected["card_set"]["selected_card_id"]
    assert restored_narrative.get_run(draft_run["id"])["status"] == "succeeded"
    restored_draft = restored_narrative.get_candidate(draft["id"])
    assert restored_draft["content"] == draft["content"]
    assert restored_draft["freshness"]["state"] == "fresh"
    restored_setting = restored_narrative.get_setting_candidate(setting["id"])
    assert restored_setting["payload"] == setting["payload"]
    assert restored_setting["freshness"]["state"] == "fresh"
    assert restored_review.get_audit(audit["id"])["freshness"]["state"] == "fresh"
    restored_findings = restored_review.list_findings(audit_id=audit["id"])
    assert [item["id"] for item in restored_findings] == [finding["id"]]
    assert restored_findings[0]["message"] == finding["message"]

    restored_delivery = restored_narrative.get_delivery(delivery["id"])
    restored_delivery_path = Path(restored_delivery["artifact_path"])
    assert restored_delivery_path.is_relative_to(restored / ".storyide" / "deliveries" / project_id)
    assert restored_delivery_path.read_bytes() == delivery_bytes
    assert restored_delivery["freshness"]["state"] == "fresh"


def test_retry_lineage_survives_zip_restore_and_unknown_child_blocks_parent_retry(tmp_path, monkeypatch):
    _outside_vault_credentials(monkeypatch, tmp_path)
    project_id = "gate-retry-lineage"
    store = _project(tmp_path, project_id)
    jobs = DurableJobService(store)
    failed = jobs.enqueue(task="audit", input={"chapter": "restore"}, idempotency_key="lineage-root")
    _, lease = jobs.claim(worker_id="backup-test", job_id=failed["id"])
    jobs.finish(failed["id"], lease, error={"code": "provider_unavailable"})
    retry = jobs.retry(failed["id"], idempotency_key="lineage-retry-2")

    archive = create_story_backup(store, tmp_path, tmp_path / "retry-lineage.zip")
    restored_root = tmp_path / "restored-retry-lineage"
    restore_story_backup(archive, restored_root, project_id=project_id)

    restored_store = StoryStateStore(restored_root, project_id=project_id)
    restored_jobs = DurableJobService(restored_store)
    assert restored_jobs.get(retry["id"])["status"] == "outcome_unknown"
    links = [event for event in restored_jobs.events(failed["id"]) if event["event_type"] == "retry_created"]
    assert len(links) == 1, links
    assert links[0]["payload"]["retry_job_id"] == retry["id"], links
    with pytest.raises(JobError, match="outcome_unknown_requires_manual_review"):
        restored_jobs.retry(failed["id"], idempotency_key="lineage-retry-3")


def test_backup_restore_keeps_a_stale_draft_candidate_stale_and_unapplicable(tmp_path, monkeypatch):
    """A backup must not make a candidate current when its source context already changed."""

    _outside_vault_credentials(monkeypatch, tmp_path)
    project_id = "gate-k07-stale-candidate"
    store = _project(tmp_path, project_id)
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(
        note_path="chapters/opening.md",
        title="灯塔来信",
        content="顾宁在灯塔里找到一封信。",
        status="completed",
    )
    narrative = NarrativeStore(store, notes_root=tmp_path)
    context = build_context(
        tmp_path,
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        scope="author",
    )
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft", context_manifest=context)
    candidate = narrative.stage_draft_candidate(
        run["id"], title="灯塔来信·候选", content="信纸背面还有一行字。"
    )

    store.create_entity(kind="character", name="后来加入的人物")
    stale = narrative.get_candidate(candidate["id"])
    assert stale["freshness"] == {"state": "stale", "reason": "source_context_changed"}

    archive = create_story_backup(store, tmp_path, tmp_path / "k07-stale-candidate.zip")
    restored = tmp_path / "restored-k07-stale-candidate"
    restore_story_backup(archive, restored, project_id=project_id)
    reopened = StoryStateStore(restored, project_id=project_id)
    restored_narrative = NarrativeStore(reopened, notes_root=restored)
    restored_candidate = restored_narrative.get_candidate(candidate["id"])

    assert restored_candidate["freshness"] == {"state": "stale", "reason": "source_context_changed"}
    with pytest.raises(NarrativeError, match="stale"):
        restored_narrative.apply_draft(
            candidate["id"],
            adapter=ChapterDocumentAdapter(restored, reopened),
        )
    assert ChapterDocumentAdapter(restored, reopened).get(chapter["id"])["content"] == chapter["content"]


def test_restore_refuses_a_torn_delivery_file_map(tmp_path):
    store = _project(tmp_path, "gate-torn-delivery-map")
    ChapterDocumentAdapter(tmp_path, store).create(
        note_path="opening.md", title="开篇", content="正文", status="completed"
    )
    NarrativeStore(store).create_delivery(title="必须跟随的历史交付")
    artifact = create_story_backup(store, tmp_path, tmp_path / "complete-delivery.zip")

    manifest = _manifest(artifact)
    artifact_id, entry = next(iter(manifest["delivery_files"].items()))
    manifest["delivery_files"].pop(artifact_id)
    manifest["files"].pop(entry["member"])
    torn = tmp_path / "torn-delivery.zip"
    with zipfile.ZipFile(artifact) as source, zipfile.ZipFile(torn, "w") as target:
        target.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8"))
        for name in source.namelist():
            if name not in {"manifest.json", entry["member"]}:
                target.writestr(name, source.read(name))

    restored = tmp_path / "restored-torn-delivery"
    with pytest.raises(BackupError, match="delivery file map does not match restored records"):
        restore_story_backup(torn, restored, project_id=store.project_id)
    assert not restored.exists()


def test_restore_refuses_a_windows_drive_relative_delivery_filename(tmp_path):
    store = _project(tmp_path, "gate-drive-relative-delivery")
    ChapterDocumentAdapter(tmp_path, store).create(
        note_path="opening.md", title="开篇", content="正文", status="completed"
    )
    NarrativeStore(store).create_delivery(title="不能逃逸到其他卷的交付")
    artifact = create_story_backup(store, tmp_path, tmp_path / "portable-delivery.zip")

    manifest = _manifest(artifact)
    delivery_id = next(iter(manifest["delivery_files"]))
    manifest["delivery_files"][delivery_id]["filename"] = "C:escape.md"
    tampered = tmp_path / "drive-relative-delivery.zip"
    with zipfile.ZipFile(artifact) as source, zipfile.ZipFile(tampered, "w") as target:
        target.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8"))
        for name in source.namelist():
            if name != "manifest.json":
                target.writestr(name, source.read(name))

    restored = tmp_path / "restored-drive-relative-delivery"
    with pytest.raises(BackupError, match="delivery file map does not match members"):
        restore_story_backup(tampered, restored, project_id=store.project_id)
    assert not restored.exists()


def test_backup_refuses_a_delivery_artifact_path_outside_the_project_directory(tmp_path):
    store = _project(tmp_path, "gate-delivery-path")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="opening.md", title="开篇", content="正文", status="completed")
    delivery = NarrativeStore(store).create_delivery(title="合法交付")
    external = tmp_path / "unrelated.md"
    external.write_text("不应被项目备份读取的外部文件", encoding="utf-8")
    with store._connect() as connection:
        connection.execute(
            "UPDATE delivery_artifacts SET artifact_path = ? WHERE id = ? AND project_id = ?",
            (str(external), delivery["id"], store.project_id),
        )

    destination = tmp_path / "unsafe-delivery.zip"
    with pytest.raises(BackupError, match="not a direct child of this project's delivery directory"):
        create_story_backup(store, tmp_path, destination)
    assert not destination.exists()


def test_backup_refuses_to_claim_a_missing_delivery_file_is_restorable(tmp_path):
    store = _project(tmp_path, "gate-missing-delivery")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="opening.md", title="开篇", content="正文", status="completed")
    delivery = NarrativeStore(store).create_delivery(title="缺失的交付")
    Path(delivery["artifact_path"]).unlink()

    destination = tmp_path / "missing-delivery.zip"
    with pytest.raises(BackupError, match="delivery artifact file is missing"):
        create_story_backup(store, tmp_path, destination)
    assert not destination.exists()


def test_backup_destination_cannot_overwrite_a_delivery_artifact(tmp_path):
    store = _project(tmp_path, "gate-delivery-destination")
    ChapterDocumentAdapter(tmp_path, store).create(
        note_path="opening.md", title="开篇", content="正文", status="completed"
    )
    delivery = NarrativeStore(store).create_delivery(title="不能被覆盖的历史")
    destination = Path(delivery["artifact_path"])
    original = destination.read_bytes()

    with pytest.raises(BackupError, match="destination must differ from a delivery artifact"):
        create_story_backup(store, tmp_path, destination)
    assert destination.read_bytes() == original


def test_backup_accepts_every_declared_delivery_format(tmp_path):
    """导出 EPUB/DOCX 之后备份必须还能做（P0-2 连带缺口）。

    后缀表以前有三份副本（`story_narrative` 的 `extension`、`story_backup` 的两处
    `expected_suffix`）。2026-11-24 加 epub/docx 时只改了一份 —— 于是作者导出 EPUB
    之后备份**整体失败**：`delivery artifact format does not match its file`。
    """

    from backend.story_narrative import DELIVERY_FORMATS

    for delivery_format in sorted(DELIVERY_FORMATS):
        project_id = f"gate-format-{delivery_format}"
        store = _project(tmp_path, project_id)
        ChapterDocumentAdapter(tmp_path, store).create(
            note_path="opening.md", title="开篇", content="正文", status="completed"
        )
        delivery = NarrativeStore(store).create_delivery(format=delivery_format, title=f"{delivery_format} 交付")
        original = Path(delivery["artifact_path"]).read_bytes()

        archive = create_story_backup(store, tmp_path, tmp_path / f"{delivery_format}.zip")
        manifest = _manifest(archive)
        assert delivery["id"] in manifest["delivery_files"], f"{delivery_format} 没有进备份清单"

        shutil.rmtree(tmp_path / ".storyide" / "deliveries" / project_id)
        restored = tmp_path / f"restored-{delivery_format}"
        restore_story_backup(archive, restored, project_id=project_id)

        reopened = StoryStateStore(restored, project_id=project_id)
        restored_delivery = NarrativeStore(reopened).get_delivery(delivery["id"])
        assert Path(restored_delivery["artifact_path"]).read_bytes() == original, f"{delivery_format} 恢复后字节不一致"
        assert restored_delivery["has_file"] is True


def test_backup_still_refuses_a_filename_that_does_not_match_its_format(tmp_path):
    """放宽的是"哪些后缀合法"，不是"后缀要不要对得上"。"""

    store = _project(tmp_path, "gate-format-mismatch")
    ChapterDocumentAdapter(tmp_path, store).create(
        note_path="opening.md", title="开篇", content="正文", status="completed"
    )
    delivery = NarrativeStore(store).create_delivery(format="markdown", title="后缀不符")
    with store._connect() as connection:
        connection.execute(
            "UPDATE delivery_artifacts SET format = 'epub' WHERE id = ? AND project_id = ?",
            (delivery["id"], store.project_id),
        )

    destination = tmp_path / "mismatch.zip"
    with pytest.raises(BackupError, match="delivery artifact format does not match its file"):
        create_story_backup(store, tmp_path, destination)
    assert not destination.exists()


def test_a_legacy_archive_without_delivery_file_members_still_restores(tmp_path):
    store = _project(tmp_path, "gate-legacy-delivery")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.create(note_path="opening.md", title="开篇", content="正文", status="completed")
    delivery = NarrativeStore(store).create_delivery(title="旧格式交付")
    current = create_story_backup(store, tmp_path, tmp_path / "current-delivery.zip")

    # Before delivery exports were added to backups, the DB row existed but the engine
    # file and its manifest map did not. Preserve that archive shape as a compatibility
    # proof instead of mistaking a missing legacy member for archive corruption.
    manifest = _manifest(current)
    removed_members = {entry["member"] for entry in manifest.pop("delivery_files").values()}
    for member in removed_members:
        manifest["files"].pop(member)
    legacy = tmp_path / "legacy-delivery.zip"
    with zipfile.ZipFile(current) as source, zipfile.ZipFile(legacy, "w") as target:
        target.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False).encode("utf-8"))
        for name in source.namelist():
            if name not in removed_members and name != "manifest.json":
                target.writestr(name, source.read(name))

    shutil.rmtree(tmp_path / ".storyide" / "deliveries" / store.project_id)
    restored = tmp_path / "restored-legacy-delivery"
    restore_story_backup(legacy, restored, project_id=store.project_id)

    reopened = StoryStateStore(restored, project_id=store.project_id)
    restored_delivery = NarrativeStore(reopened).get_delivery(delivery["id"])
    assert restored_delivery["id"] == delivery["id"]
    assert restored_delivery["metadata"]["title"] == "旧格式交付"


def test_restore_removes_its_private_staging_tree_after_publication(tmp_path):
    store = _project(tmp_path, "gate-restore-staging")
    artifact = create_story_backup(store, tmp_path, tmp_path / "staging.zip")
    restored = tmp_path / "restored-staging"

    restore_story_backup(artifact, restored, project_id=store.project_id)

    assert (restored / RESTORED_DB).is_file()
    assert list(tmp_path.glob(f".{restored.name}.restore-*")) == []


def test_a_restored_project_still_reads_its_conversation_and_its_commit_history(tmp_path, monkeypatch):
    """K01 §8-1 那句"恢复承诺覆盖到哪一层"要正面证据：行数对上 ≠ **读得回来**。

    对账清单看的是每张表有几行；这一条读的是两处"必须按原样问得回来"的界面 ——
    会话时间线（session / turn / 事件 / 产物）与 Story Commit 历史（提交列表 + 一次差分）。
    缺任何一层，作者看到的就是一份"清单说完整、界面却是空的"的恢复。
    """
    _outside_vault_credentials(monkeypatch, tmp_path)
    store = _project(tmp_path, "gate-history")
    agent, session_id, artifact_id = _stage_artifact(store)
    # 顺序照 `diff_commit` 的语义来：它比的是"那次提交 → 现在的库"，所以先立基线再改动，
    # 否则差分是空的，这条判据就只是在量"什么也没发生"。
    commit = store.create_commit(message="恢复门禁的起点")
    entity = store.create_entity(kind="character", name="示例人物")
    before_commits = [row["id"] for row in store.list_commits()]

    artifact = create_story_backup(store, tmp_path, tmp_path / "history.zip")
    restored = tmp_path / "restored-history"
    restore_story_backup(artifact, restored, project_id="gate-history")

    back = StoryStateStore(restored, project_id="gate-history")
    timeline = AgentStore(back).get_timeline(session_id, after=0, limit=50)
    assert [turn["prompt"] for turn in timeline["turns"]] == ["写一段"], timeline["turns"]
    assert ARTIFACT_BODY in json.dumps(timeline, ensure_ascii=False), (
        "恢复后的时间线读不回那一轮的正文：作者会看到一条空的对话"
    )
    assert timeline["events"], "恢复后事件流是空的（对外读的那半没跟过来）"
    assert commit["id"] in [row["id"] for row in back.list_commits()], "Story Commit 历史没跟着恢复"
    assert [row["id"] for row in back.list_commits()] == before_commits, "提交顺序变了"
    diff = back.diff_commit(commit["id"])
    assert [row["id"] for row in diff["entities"]["added"]] == [entity["id"]], (
        f"差分读不回那一笔新增：{diff['entities']}"
    )


# ── SV08：派生索引也是项目数据，也不能冒充恢复后就绪 ──────────────────────────────

INDEX_TABLES_FOR_GATES = (
    "story_rag_index_heads",
    "story_rag_index_documents",
    "story_rag_index_vectors",
    "story_rag_index_tokens",
)


def test_a_project_backup_carries_only_this_projects_index_rows(tmp_path):
    """索引行也是项目数据：不许以"派生"为由把别的项目的切片带出去。"""

    from backend.story_rag import ensure_rag_index

    alpha = StoryStateStore(tmp_path, project_id="alpha")
    alpha.get_project()
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta.get_project()
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("灯塔规则。", encoding="utf-8")
    ensure_rag_index(notes, alpha, full=True)
    ensure_rag_index(notes, beta, full=True)

    artifact = create_story_backup(alpha, tmp_path, tmp_path / "index-scope.zip")
    restored = tmp_path / "restored-index-scope"
    restore_story_backup(artifact, restored, project_id="alpha")
    restored_store = StoryStateStore(restored, project_id="alpha")

    with sqlite3.connect(restored_store.knowledge_db_path) as connection:
        for table in INDEX_TABLES_FOR_GATES:
            rows = connection.execute(f'SELECT project_id FROM "{table}"').fetchall()
            assert rows, f"{table} 的索引行没进备份"
            assert {str(row[0]) for row in rows} == {"alpha"}, (table, rows)


def test_a_restored_index_is_not_ready_until_it_is_rebuilt(tmp_path):
    """换了一棵树（root 变了）的索引只能是 dirty/missing，不许标 ready。"""

    from backend.story_rag import embedding_spec, ensure_rag_index
    from backend.story_rag_index_contracts import config_id, notes_root_key
    from backend.story_rag_index_repository import RagIndexRepository

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("灯塔规则。", encoding="utf-8")
    ensure_rag_index(notes, store, full=True)

    artifact = create_story_backup(store, tmp_path, tmp_path / "index-root.zip")
    restored = tmp_path / "restored-index-root"
    restore_story_backup(artifact, restored, project_id="alpha")
    restored_store = StoryStateStore(restored, project_id="alpha")

    repo = RagIndexRepository(restored_store)
    restored_notes = restored / "notes"
    if restored_notes.is_dir():
        status = repo.read_status(notes_root_key(restored_notes), config_id(embedding_spec(restored_store, create=False)))
    else:
        status = repo.read_status(notes_root_key(notes), config_id(embedding_spec(restored_store, create=False)))
    assert status["phase"] in {"dirty", "missing"}, status


def test_a_restored_index_with_a_corrupt_blob_never_answers_from_it(tmp_path):
    """恢复出来的库里要是有坏 BLOB：宁可不答，也不许按"就绪"拿它排序。"""

    from backend.story_rag import _dense_search, ensure_rag_index

    store = StoryStateStore(tmp_path, project_id="alpha")
    store.get_project()
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("灯塔规则：潮汐改变时，灯火必须熄灭。", encoding="utf-8")
    ensure_rag_index(notes, store, full=True)

    artifact = create_story_backup(store, tmp_path, tmp_path / "index-blob.zip")
    restored = tmp_path / "restored-index-blob"
    restore_story_backup(artifact, restored, project_id="alpha")
    restored_store = StoryStateStore(restored, project_id="alpha")
    restored_notes = next(
        path for path in (restored / "notes", restored) if path.is_dir()
    )
    # 把 stamp 对上当前文件，让 reconcile 认为这篇没变 —— 否则它会先把坏 BLOB 重建成好向量，
    # 那就量不到“坏数据不得被拿来排序”这一条了。
    from backend.story_rag_index_contracts import notes_root_key

    info = (restored_notes / "a.md").stat()
    with sqlite3.connect(restored_store.knowledge_db_path) as connection:
        # 让 root/config 也“对得上”：否则 reconcile 会把这棵树当成新根，重建出一个
        # 干净 generation，那这一条就又量不到坏数据了。
        connection.execute(
            "UPDATE story_rag_index_heads SET root_key = ?", (notes_root_key(restored_notes),)
        )
        connection.execute(
            "UPDATE story_rag_index_documents SET size = ?, mtime_ns = ?, ctime_ns = ?",
            (int(info.st_size), int(info.st_mtime_ns), int(info.st_ctime_ns)),
        )
        connection.execute("UPDATE story_rag_index_vectors SET embedding_blob = x'000102'")

    dense, trace, index = _dense_search(restored_notes, restored_store, "灯塔", limit=5)
    assert dense == [], f"坏 BLOB 被拿来排序了：{dense}"
    assert trace["status"] == "unavailable", trace
