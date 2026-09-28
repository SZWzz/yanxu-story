from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.story_backup import create_story_backup, restore_story_backup
from backend.story_knowledge import _find_entity_for_rule
from backend.story_state import StoryStateError, StoryStateStore


def _seed_legacy_knowledge_vault(root):
    database = root / ".storyide" / "story.sqlite3"
    database.parent.mkdir(parents=True)
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE projects (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE entities (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '', aliases_json TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'active', metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(project_id, kind, name)
        );
        CREATE TABLE facts (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, subject_entity_id TEXT NOT NULL,
            predicate TEXT NOT NULL, object_entity_id TEXT, object_value TEXT,
            status TEXT NOT NULL DEFAULT 'active', evidence_json TEXT NOT NULL DEFAULT '[]',
            valid_from TEXT, valid_to TEXT, source TEXT NOT NULL DEFAULT 'author',
            confidence TEXT NOT NULL DEFAULT 'confirmed', revision_id TEXT NOT NULL DEFAULT 'initial',
            notes TEXT NOT NULL DEFAULT '', metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            FOREIGN KEY(subject_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
            FOREIGN KEY(object_entity_id) REFERENCES entities(id) ON DELETE CASCADE
        );
        CREATE TABLE threads (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'open',
            entity_ids_json TEXT NOT NULL DEFAULT '[]', chapter_ids_json TEXT NOT NULL DEFAULT '[]',
            revision_id TEXT NOT NULL DEFAULT 'initial', metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE relationships (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, source_entity_id TEXT NOT NULL,
            target_entity_id TEXT NOT NULL, relation_type TEXT NOT NULL, direction TEXT NOT NULL DEFAULT 'directed',
            status TEXT NOT NULL DEFAULT 'active', evidence_json TEXT NOT NULL DEFAULT '[]',
            valid_from TEXT, valid_to TEXT, visibility TEXT NOT NULL DEFAULT 'public',
            source TEXT NOT NULL DEFAULT 'author', confidence TEXT NOT NULL DEFAULT 'confirmed',
            revision_id TEXT NOT NULL DEFAULT 'initial', notes TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            FOREIGN KEY(source_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
            FOREIGN KEY(target_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
            UNIQUE(project_id, source_entity_id, target_entity_id, relation_type)
        );
        INSERT INTO projects (id, name, description, created_at, updated_at)
            VALUES ('alpha', 'Alpha', '', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
        INSERT INTO entities (id, project_id, kind, name, created_at, updated_at)
            VALUES
                ('ent-a', 'alpha', 'character', 'A', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),
                ('ent-b', 'alpha', 'character', 'B', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
        INSERT INTO facts (
            id, project_id, subject_entity_id, predicate, object_value, revision_id, created_at, updated_at
        ) VALUES (
            'fact-a', 'alpha', 'ent-a', 'knows', 'the old archive', 'initial',
            '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
        );
        INSERT INTO threads (id, project_id, title, revision_id, created_at, updated_at)
            VALUES ('thread-a', 'alpha', 'Old thread', 'legacy-thread:42', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
        INSERT INTO relationships (
            id, project_id, source_entity_id, target_entity_id, relation_type, revision_id, created_at, updated_at
        ) VALUES (
            'rel-a', 'alpha', 'ent-a', 'ent-b', 'friends_with', 'document:rel:17',
            '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
        );
        """
    )
    connection.commit()
    connection.close()
    return database


def test_legacy_knowledge_revisions_migrate_losslessly_and_only_once(tmp_path):
    database = _seed_legacy_knowledge_vault(tmp_path / "legacy")

    first_open = StoryStateStore(tmp_path / "legacy", project_id="alpha")
    records = {
        "entity": first_open.get_entity("ent-a"),
        "fact": first_open.get_fact("fact-a"),
        "relationship": first_open.get_relationship("rel-a"),
        "thread": first_open.get_thread("thread-a"),
    }
    source_stamps = {
        "entity": None,
        "fact": "initial",
        "relationship": "document:rel:17",
        "thread": "legacy-thread:42",
    }
    old_ids = {"entity": "ent-a", "fact": "fact-a", "relationship": "rel-a", "thread": "thread-a"}
    for kind, record in records.items():
        assert record["id"] == old_ids[kind]
        assert record["source_stamp"] == source_stamps[kind]
        assert record["revision_id"] not in {None, "", source_stamps[kind], "initial"}
    first_tokens = {kind: record["revision_id"] for kind, record in records.items()}
    assert records["fact"]["subject_entity_id"] == "ent-a"
    assert records["relationship"]["source_entity_id"] == "ent-a"
    assert records["thread"]["project_id"] == "alpha"
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    second_open = StoryStateStore(tmp_path / "legacy", project_id="alpha")
    reopened = {
        "entity": second_open.get_entity("ent-a"),
        "fact": second_open.get_fact("fact-a"),
        "relationship": second_open.get_relationship("rel-a"),
        "thread": second_open.get_thread("thread-a"),
    }
    assert {kind: row["revision_id"] for kind, row in reopened.items()} == first_tokens
    assert {kind: row["source_stamp"] for kind, row in reopened.items()} == source_stamps


def test_same_name_entities_keep_distinct_ids_and_ambiguous_name_resolution_refuses(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    first = store.create_entity(kind="character", name="示例人物")
    second = store.create_entity(kind="character", name="示例人物")
    assert first["id"] != second["id"]
    with pytest.raises(StoryStateError, match="ambiguous entity reference"):
        _find_entity_for_rule(
            store.list_entities(status=None), {}, kind="character", name="示例人物",
        )


def _make_record(store: StoryStateStore, kind: str):
    person = store.create_entity(kind="character", name=f"{kind} person")
    other = store.create_entity(kind="organization", name=f"{kind} organization")
    if kind == "entity":
        return person
    if kind == "fact":
        return store.create_fact(
            subject_entity_id=person["id"], predicate="knows", object_value="the archive",
            source_stamp="doc:fact-1",
        )
    if kind == "relationship":
        return store.create_relationship(
            source_entity_id=person["id"], target_entity_id=other["id"], relation_type="member_of",
            source_stamp="doc:relationship-1",
        )
    if kind == "thread":
        return store.create_thread(title="The sealed archive", source_stamp="doc:thread-1")
    raise AssertionError(kind)


def _update_record(store: StoryStateStore, kind: str, record_id: str, expected: str | None, **changes):
    updater = {
        "entity": store.update_entity,
        "fact": store.update_fact,
        "relationship": store.update_relationship,
        "thread": store.update_thread,
    }[kind]
    return updater(record_id, expected_revision_id=expected, **changes)


@pytest.mark.parametrize("kind", ["entity", "fact", "relationship", "thread"])
def test_knowledge_post_is_server_versioned_and_patch_is_required_cas(tmp_path, kind):
    store = StoryStateStore(tmp_path, project_id="alpha")
    record = _make_record(store, kind)
    assert record["revision_id"] not in {"", "initial"}
    if kind != "entity":
        assert record["source_stamp"].startswith("doc:")

    old_revision = record["revision_id"]
    changes = {"name": "Edited"} if kind == "entity" else ({"summary": "Edited"} if kind == "thread" else {"notes": "Edited"})
    with pytest.raises(StoryStateError, match="expected_revision_required"):
        _update_record(store, kind, record["id"], None, **changes)
    assert {
        "entity": store.get_entity, "fact": store.get_fact,
        "relationship": store.get_relationship, "thread": store.get_thread,
    }[kind](record["id"])["revision_id"] == old_revision

    with pytest.raises(StoryStateError, match="revision_conflict"):
        _update_record(store, kind, record["id"], "stale-token", **changes)
    updated = _update_record(store, kind, record["id"], old_revision, **changes)
    assert updated["revision_id"] != old_revision
    assert updated["source_stamp"] == record.get("source_stamp")
    with pytest.raises(StoryStateError, match="empty_patch"):
        _update_record(store, kind, record["id"], updated["revision_id"])


def test_patch_race_cannot_overwrite_the_concurrent_commit(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path, project_id="alpha")
    fact = _make_record(store, "fact")
    original_replace = StoryStateStore._replace_fact
    raced = False

    def commit_competing_write(self, fact_id, current, merged, expected_revision_id, expected_updated_at=None):
        nonlocal raced
        if not raced:
            raced = True
            with self._connect() as connection:
                connection.execute(
                    "UPDATE facts SET notes = ?, revision_id = ? WHERE id = ? AND project_id = ?",
                    ("concurrent writer", "rev:concurrent", fact_id, self.project_id),
                )
        return original_replace(self, fact_id, current, merged, expected_revision_id, expected_updated_at)

    monkeypatch.setattr(StoryStateStore, "_replace_fact", commit_competing_write)
    with pytest.raises(StoryStateError, match="revision_conflict"):
        store.update_fact(fact["id"], expected_revision_id=fact["revision_id"], notes="stale writer")
    current = store.get_fact(fact["id"])
    assert current["notes"] == "concurrent writer"
    assert current["revision_id"] == "rev:concurrent"


def test_history_restore_reissues_knowledge_versions_but_keeps_source_stamps(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="A")
    other = store.create_entity(kind="organization", name="Archive")
    fact = store.create_fact(
        subject_entity_id=entity["id"], predicate="knows", object_value="the archive", source_stamp="doc:fact",
    )
    relationship = store.create_relationship(
        source_entity_id=entity["id"], target_entity_id=other["id"], relation_type="member_of",
        source_stamp="doc:relationship",
    )
    thread = store.create_thread(title="The sealed archive", source_stamp="doc:thread")
    originals = {"entity": entity, "fact": fact, "relationship": relationship, "thread": thread}
    commit = store.create_commit(message="Before changing knowledge")

    for kind, record in originals.items():
        change = {"summary": "changed"} if kind in {"entity", "thread"} else {"notes": "changed"}
        _update_record(store, kind, record["id"], record["revision_id"], **change)

    store.restore_commit(commit["id"])
    restored = {
        "entity": store.get_entity(entity["id"]),
        "fact": store.get_fact(fact["id"]),
        "relationship": store.get_relationship(relationship["id"]),
        "thread": store.get_thread(thread["id"]),
    }
    commit_snapshot = store.get_commit(commit["id"])["snapshot"]
    collection_names = {"entity": "entities", "fact": "facts", "relationship": "relationships", "thread": "threads"}
    for kind, record in restored.items():
        assert record["revision_id"] != originals[kind]["revision_id"]
        committed = next(item for item in commit_snapshot[collection_names[kind]] if item["id"] == record["id"])
        assert record["revision_id"] != committed["revision_id"]
        assert record["source_stamp"] == originals[kind].get("source_stamp")


def test_http_rejects_caller_versions_and_requires_patch_cas(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    person = client.post("/api/story/entities", json={"kind": "character", "name": "A"}).json()
    organization = client.post("/api/story/entities", json={"kind": "organization", "name": "Archive"}).json()

    caller_version_payloads = [
        ("/api/story/entities", {"kind": "character", "name": "Forged", "revision_id": "caller:1"}),
        ("/api/story/facts", {
            "subject_entity_id": person["id"], "predicate": "knows", "object_value": "Archive",
            "revision_id": "caller:1",
        }),
        ("/api/story/relationships", {
            "source_entity_id": person["id"], "target_entity_id": organization["id"],
            "relation_type": "member_of", "revision_id": "caller:1",
        }),
        ("/api/story/threads", {"title": "Thread", "revision_id": "caller:1"}),
    ]
    for endpoint, payload in caller_version_payloads:
        rejected = client.post(endpoint, json=payload)
        assert rejected.status_code == 400, (endpoint, rejected.text)
        assert rejected.json()["detail"]["code"] == "revision_id_is_server_managed"

    fact = client.post("/api/story/facts", json={
        "subject_entity_id": person["id"], "predicate": "knows", "object_value": "Archive",
        "source_stamp": "manual:source",
    })
    assert fact.status_code == 200, fact.text
    before = fact.json()
    assert before["revision_id"] not in {"", "initial", "manual:source"}
    assert before["source_stamp"] == "manual:source"

    missing = client.patch(f"/api/story/facts/{before['id']}", json={"notes": "must not write"})
    assert missing.status_code == 400
    assert missing.json()["detail"]["code"] == "expected_revision_required"
    stale = client.patch(f"/api/story/facts/{before['id']}", json={
        "expected_revision_id": "stale-token", "notes": "must not write",
    })
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "revision_conflict"
    empty = client.patch(f"/api/story/facts/{before['id']}", json={
        "expected_revision_id": before["revision_id"],
    })
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "empty_patch"
    unchanged = client.get(f"/api/story/facts/{before['id']}").json()
    assert unchanged["revision_id"] == before["revision_id"]
    assert unchanged["notes"] == before["notes"]

    saved = client.patch(f"/api/story/facts/{before['id']}", json={
        "expected_revision_id": before["revision_id"], "notes": "accepted",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["revision_id"] != before["revision_id"]
    assert saved.json()["source_stamp"] == "manual:source"


def test_http_entity_and_relationship_patch_require_current_revision(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    entity = client.post(
        "/api/story/entities", json={"kind": "character", "name": "Luna", "summary": "Before"}
    ).json()
    organization = client.post(
        "/api/story/entities", json={"kind": "organization", "name": "Archive"}
    ).json()
    relationship = client.post("/api/story/relationships", json={
        "source_entity_id": entity["id"],
        "target_entity_id": organization["id"],
        "relation_type": "member_of",
    }).json()

    for endpoint, original, field, value, fetch_current in (
        (
            f"/api/story/entities/{entity['id']}", entity, "summary", "After",
            lambda: client.get(f"/api/story/entities/{entity['id']}").json(),
        ),
        (
            f"/api/story/relationships/{relationship['id']}", relationship, "notes", "After",
            lambda: next(
                row for row in client.get("/api/story/relationships").json()["relationships"]
                if row["id"] == relationship["id"]
            ),
        ),
    ):
        missing = client.patch(endpoint, json={field: value})
        assert missing.status_code == 400, missing.text
        assert missing.json()["detail"]["code"] == "expected_revision_required"
        stale = client.patch(endpoint, json={
            "expected_revision_id": "stale-token", field: value,
        })
        assert stale.status_code == 409, stale.text
        assert stale.json()["detail"]["code"] == "revision_conflict"
        current = fetch_current()
        assert current["revision_id"] == original["revision_id"]
        assert current.get(field) == original.get(field)

        updated = client.patch(endpoint, json={
            "expected_revision_id": original["revision_id"], field: value,
        })
        assert updated.status_code == 200, updated.text
        assert updated.json()[field] == value
        assert updated.json()["revision_id"] != original["revision_id"]


def test_backup_restore_preserves_knowledge_revision_and_source_fields(tmp_path):
    source_root = tmp_path / "source-vault"
    store = StoryStateStore(source_root, project_id="alpha")
    entity = store.create_entity(kind="character", name="A")
    fact = store.create_fact(
        subject_entity_id=entity["id"], predicate="knows", object_value="Archive",
        source_stamp="doc:fact",
    )
    thread = store.create_thread(title="The sealed archive", source_stamp="doc:thread")
    artifact = create_story_backup(store, source_root, tmp_path / "knowledge.zip")

    restored_root = tmp_path / "restored-vault"
    restore_story_backup(artifact, restored_root, project_id="alpha")
    restored = StoryStateStore(restored_root, project_id="alpha")
    for original, loaded in (
        (entity, restored.get_entity(entity["id"])),
        (fact, restored.get_fact(fact["id"])),
        (thread, restored.get_thread(thread["id"])),
    ):
        assert loaded["revision_id"] == original["revision_id"]
        assert loaded["source_stamp"] == original.get("source_stamp")
