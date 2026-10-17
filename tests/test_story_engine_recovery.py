from __future__ import annotations

import pytest

from backend.document_service import DocumentService
from backend.story_engine_recovery import StoryEngineDocumentCoordinator
from backend.story_engine_queries import StoryEngineQueryError, StoryEngineQueryService
from backend.story_state import StoryStateStore


class SimulatedProcessCrash(BaseException):
    """Bypass ordinary error handling to model process death at a file boundary."""


def _store(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    return store


def _files(notes_root):
    (notes_root / "entities.md").write_text("entity-before\n", encoding="utf-8")
    (notes_root / "extensions.md").write_text("extension-before\n", encoding="utf-8")
    return [
        {"path": "entities.md", "before": "entity-before\n", "after": "entity-after\n"},
        {"path": "extensions.md", "before": "extension-before\n", "after": "extension-after\n"},
    ]


def _database_commit(store, calls):
    def apply():
        calls.append("called")
        commit = store.create_commit(message="aggregate", author="author:test")
        return {"commit_id": commit["id"]}

    return apply


def test_recovery_finishes_documents_after_database_commit_and_process_crash(tmp_path, monkeypatch):
    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    files = _files(notes_root)
    calls: list[str] = []
    original_save_path = DocumentService.save_path

    def save_then_crash(service, relative_path, content, **kwargs):
        result = original_save_path(service, relative_path, content, **kwargs)
        if relative_path == "entities.md":
            raise SimulatedProcessCrash()
        return result

    coordinator = StoryEngineDocumentCoordinator(store, notes_root)
    with monkeypatch.context() as patch:
        patch.setattr(DocumentService, "save_path", save_then_crash)
        with pytest.raises(SimulatedProcessCrash):
            coordinator.commit(
                "story-engine:proposal-1",
                args_hash="args-1",
                files=files,
                database_apply=_database_commit(store, calls),
            )

    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "entity-after\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "extension-before\n"
    assert len(store.list_commits()) == 1

    recovered = StoryEngineDocumentCoordinator(store, notes_root).reconcile(
        "story-engine:proposal-1"
    )

    assert recovered["sync_status"] == "applied"
    assert recovered["database_result"]["commit_id"] == store.list_commits()[0]["id"]
    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "entity-after\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "extension-after\n"
    assert calls == ["called"]

    replayed = StoryEngineDocumentCoordinator(store, notes_root).commit(
        "story-engine:proposal-1",
        args_hash="args-1",
        files=files,
        database_apply=_database_commit(store, calls),
    )
    assert replayed["sync_status"] == "applied"
    assert replayed["replayed"] is True
    assert calls == ["called"]


def test_recovery_marks_unknown_and_preserves_concurrent_author_edit(tmp_path, monkeypatch):
    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    files = _files(notes_root)
    calls: list[str] = []
    original_save_path = DocumentService.save_path

    def save_then_crash(service, relative_path, content, **kwargs):
        result = original_save_path(service, relative_path, content, **kwargs)
        if relative_path == "entities.md":
            raise SimulatedProcessCrash()
        return result

    coordinator = StoryEngineDocumentCoordinator(store, notes_root)
    with monkeypatch.context() as patch:
        patch.setattr(DocumentService, "save_path", save_then_crash)
        with pytest.raises(SimulatedProcessCrash):
            coordinator.commit(
                "story-engine:proposal-2",
                args_hash="args-2",
                files=files,
                database_apply=_database_commit(store, calls),
            )

    (notes_root / "entities.md").write_text("author-edit\n", encoding="utf-8")
    recovered = StoryEngineDocumentCoordinator(store, notes_root).reconcile(
        "story-engine:proposal-2"
    )

    assert recovered["sync_status"] == "outcome_unknown"
    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "author-edit\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "extension-before\n"
    assert len(store.list_commits()) == 1

    replayed = StoryEngineDocumentCoordinator(store, notes_root).commit(
        "story-engine:proposal-2",
        args_hash="args-2",
        files=files,
        database_apply=_database_commit(store, calls),
    )

    assert replayed["sync_status"] == "outcome_unknown"
    assert replayed["replayed"] is True
    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "author-edit\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "extension-before\n"
    assert calls == ["called"]


def test_startup_recovery_reconciles_batches_after_reopening_the_store(tmp_path, monkeypatch):
    from backend.story_engine_recovery import recover_story_engine_batches

    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    files = _files(notes_root)
    calls: list[str] = []
    original_save_path = DocumentService.save_path

    def save_then_crash(service, relative_path, content, **kwargs):
        result = original_save_path(service, relative_path, content, **kwargs)
        if relative_path == "entities.md":
            raise SimulatedProcessCrash()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(DocumentService, "save_path", save_then_crash)
        with pytest.raises(SimulatedProcessCrash):
            StoryEngineDocumentCoordinator(store, notes_root).commit(
                "story-engine:startup-recovery",
                args_hash="startup-recovery-args",
                files=files,
                database_apply=_database_commit(store, calls),
            )

    reopened = StoryStateStore(store.vault_root, project_id="alpha")
    outcomes = recover_story_engine_batches(reopened, notes_root)

    assert [item["operation_id"] for item in outcomes] == ["story-engine:startup-recovery"]
    assert outcomes[0]["sync_status"] == "applied"
    assert len(reopened.list_commits()) == 1
    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "entity-after\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "extension-after\n"


def test_startup_recovery_classifies_a_database_uncommitted_batch_as_retryable(tmp_path):
    from backend.document_store import DocumentStore
    from backend.story_engine_recovery import recover_story_engine_batches

    store = _store(tmp_path)
    journal = DocumentStore(store)
    journal.begin_story_engine_batch(
        "story-engine:interrupted-before-db",
        args_hash="uncommitted-args",
        manifest={"files": [], "affected_records": []},
    )

    outcomes = recover_story_engine_batches(store, tmp_path / "notes")

    assert outcomes[0]["sync_status"] == "not_committed"
    batch = journal.get_story_engine_batch("story-engine:interrupted-before-db")
    assert batch["status"] == "failed"
    assert batch["error_code"] == "database_not_committed"
    assert store.list_commits() == []


def test_a_real_child_process_crash_recovers_the_remaining_document_after_restart(tmp_path):
    from pathlib import Path

    from child_process import run_python_child
    from backend.story_engine_recovery import recover_story_engine_batches

    vault = tmp_path / "process-vault"
    notes_root = tmp_path / "process-notes"
    child = r'''
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from backend.document_service import DocumentService
from backend.story_engine_recovery import StoryEngineDocumentCoordinator
from backend.story_state import StoryStateStore

vault = Path(sys.argv[2])
notes_root = Path(sys.argv[3])
notes_root.mkdir(parents=True, exist_ok=True)
catalog = StoryStateStore(vault, project_id="default")
catalog.create_project(project_id="alpha", name="alpha")
store = StoryStateStore(vault, project_id="alpha")
(notes_root / "entities.md").write_text("entity-before\n", encoding="utf-8")
(notes_root / "extensions.md").write_text("extension-before\n", encoding="utf-8")
files = [
    {"path": "entities.md", "before": "entity-before\n", "after": "entity-after\n"},
    {"path": "extensions.md", "before": "extension-before\n", "after": "extension-after\n"},
]
original = DocumentService.save_path
def save_then_exit(service, relative_path, content, **kwargs):
    result = original(service, relative_path, content, **kwargs)
    if relative_path == "entities.md":
        os._exit(71)
    return result
DocumentService.save_path = save_then_exit
def apply():
    commit = store.create_commit(message="process crash", author="author:test")
    return {"commit_id": commit["id"]}
StoryEngineDocumentCoordinator(store, notes_root).commit(
    "story-engine:process-crash",
    args_hash="process-crash-args",
    files=files,
    database_apply=apply,
)
os._exit(72)
'''

    result = run_python_child(
        ["-c", child, str(Path(__file__).resolve().parents[1]), str(vault), str(notes_root)],
        timeout=30,
    )
    assert result.returncode == 71, result.stdout + result.stderr

    reopened = StoryStateStore(vault, project_id="alpha")
    outcomes = recover_story_engine_batches(reopened, notes_root)

    assert [item["sync_status"] for item in outcomes] == ["applied"]
    assert len(reopened.list_commits()) == 1
    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "entity-after\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "extension-after\n"


def test_a_real_child_process_crash_before_database_commit_is_retryable(tmp_path):
    from pathlib import Path

    from child_process import run_python_child
    from backend.story_engine_recovery import recover_story_engine_batches

    vault = tmp_path / "precommit-vault"
    notes_root = tmp_path / "precommit-notes"
    child = r'''
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from backend.story_engine_recovery import StoryEngineDocumentCoordinator
from backend.story_state import StoryStateStore

vault = Path(sys.argv[2])
notes_root = Path(sys.argv[3])
notes_root.mkdir(parents=True, exist_ok=True)
catalog = StoryStateStore(vault, project_id="default")
catalog.create_project(project_id="alpha", name="alpha")
store = StoryStateStore(vault, project_id="alpha")
(notes_root / "entities.md").write_text("entity-before\n", encoding="utf-8")
coordinator = StoryEngineDocumentCoordinator(store, notes_root)
def crash_before_database_apply(_manifest):
    os._exit(70)
coordinator._verify_before_images = crash_before_database_apply
coordinator.commit(
    "story-engine:precommit-crash",
    args_hash="precommit-crash-args",
    files=[{"path": "entities.md", "before": "entity-before\n", "after": "entity-after\n"}],
    database_apply=lambda: {"unexpected": "database apply ran"},
)
os._exit(71)
'''

    result = run_python_child(
        ["-c", child, str(Path(__file__).resolve().parents[1]), str(vault), str(notes_root)],
        timeout=30,
    )
    assert result.returncode == 70, result.stdout + result.stderr

    reopened = StoryStateStore(vault, project_id="alpha")
    outcomes = recover_story_engine_batches(reopened, notes_root)

    assert [item["sync_status"] for item in outcomes] == ["not_committed"]
    assert reopened.list_commits() == []
    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "entity-before\n"


def test_project_deletion_removes_the_story_engine_batch_journal(tmp_path):
    from backend.document_store import DocumentStore

    store = _store(tmp_path)
    journal = DocumentStore(store)
    journal.begin_story_engine_batch(
        "story-engine:delete-project",
        args_hash="delete-project-args",
        manifest={"files": [], "affected_records": []},
    )

    deleted = store.delete_project("alpha")

    assert deleted["deleted_rows"]["document_operations"] == 1
    assert journal.get_story_engine_batch("story-engine:delete-project") is None


def test_database_failure_never_writes_any_document(tmp_path):
    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    files = _files(notes_root)

    def fail_database_commit():
        raise RuntimeError("injected database failure")

    with pytest.raises(RuntimeError, match="injected database failure"):
        StoryEngineDocumentCoordinator(store, notes_root).commit(
            "story-engine:proposal-3",
            args_hash="args-3",
            files=files,
            database_apply=fail_database_commit,
        )

    assert (notes_root / "entities.md").read_text(encoding="utf-8") == "entity-before\n"
    assert (notes_root / "extensions.md").read_text(encoding="utf-8") == "extension-before\n"
    assert store.list_commits() == []


def test_pending_document_batch_blocks_affected_reads_until_reconciliation(tmp_path, monkeypatch):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    unrelated = store.create_entity(kind="character", name="乙")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    files = _files(notes_root)
    original_save_path = DocumentService.save_path

    def save_then_crash(service, relative_path, content, **kwargs):
        result = original_save_path(service, relative_path, content, **kwargs)
        if relative_path == "entities.md":
            raise SimulatedProcessCrash()
        return result

    coordinator = StoryEngineDocumentCoordinator(store, notes_root)
    with monkeypatch.context() as patch:
        patch.setattr(DocumentService, "save_path", save_then_crash)
        with pytest.raises(SimulatedProcessCrash):
            coordinator.commit(
                "story-engine:proposal-4",
                args_hash="args-4",
                files=files,
                affected_records=[f"entity:{person['id']}"],
                database_apply=_database_commit(store, []),
            )

    with pytest.raises(StoryEngineQueryError) as error:
        StoryEngineQueryService(store).query_state(person["id"])
    assert error.value.code == "sync_pending"
    assert (
        StoryEngineQueryService(store).query_state(unrelated["id"])
        ["domains"]["canonical"]["entity"]["id"]
        == unrelated["id"]
    )

    documents = DocumentService(store, notes_root)
    registered = documents.documents.find_by_path("entities.md")
    assert registered is not None
    with pytest.raises(Exception, match="sync_pending"):
        documents.read_text(registered["document_id"])
