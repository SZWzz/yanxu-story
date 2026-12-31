"""Common HTTP and linked-document guarantees for built-in entity profiles."""

import asyncio

from fastapi import HTTPException
import pytest

from backend.document_service import DocumentService
from backend.http.routers import story_records
from backend.story_documents import content_fingerprint
from backend.story_knowledge import sync_story_record
from backend.story_state import StoryStateError, StoryStateStore


@pytest.fixture(params=[
    ("character", "personality", "人物.md", story_records.update_story_character_profile),
    ("organization", "purpose", "人物.md", story_records.update_story_organization_profile),
    ("faction", "stance", "人物.md", story_records.update_story_faction_profile),
    ("world", "geography", "世界资料.md", story_records.update_story_world_profile),
    ("world_rule", "effect", "世界.md", story_records.update_story_world_rule_profile),
    ("term", "domain", "世界.md", story_records.update_story_term_profile),
    ("place", "environment", "世界.md", story_records.update_story_place_profile),
    ("location", "environment", "世界.md", story_records.update_story_place_profile),
    ("object", "category", "世界.md", story_records.update_story_object_profile),
    ("item", "category", "世界.md", story_records.update_story_object_profile),
], ids=lambda case: case[0])
def linked_profile(request, tmp_path, monkeypatch):
    kind, field, filename, patch = request.param
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir()
    entity = store.create_entity(kind=kind, name="测试条目")
    sync_story_record(notes, store, "entity", entity)
    monkeypatch.setattr(story_records, "get_story_store", {"alpha": store}.__getitem__)
    monkeypatch.setattr(
        story_records, "get_project_notes_dir", lambda project_id, create=False: {"alpha": notes}[project_id],
    )

    def update(revision=entity["revision_id"], **extra):
        data = {"profile": {field: "新内容"}, "expected_revision_id": revision, **extra}
        return asyncio.run(patch(entity["id"], data, project_id="alpha"))

    return notes / filename, update


def test_profile_patch_reports_unknown_write_once(linked_profile, monkeypatch):
    path, update = linked_profile
    original = path.read_text(encoding="utf-8")
    attempts = []

    def unknown(self, relative_path, content, *, expected_fingerprint, **kwargs):
        attempts.append((relative_path, expected_fingerprint))
        raise StoryStateError("operation outcome unknown: pending document operation")

    monkeypatch.setattr(DocumentService, "save_path", unknown)
    with pytest.raises(HTTPException) as failure:
        update()
    assert attempts == [(path.name, content_fingerprint(original))]
    assert failure.value.status_code == 503
    assert failure.value.detail == {
        "code": "outcome_unknown",
        "message": "operation outcome unknown: pending document operation",
    }


def test_profile_patch_guards_revisions_and_reports_no_op(linked_profile):
    path, update = linked_profile
    with pytest.raises(HTTPException) as invalid:
        update(revision_id="client-assigned")
    assert invalid.value.detail["code"] == "revision_id_is_server_managed"
    with pytest.raises(HTTPException) as extra:
        update(unexpected=True)
    assert extra.value.status_code == 400
    with pytest.raises(HTTPException) as bad_field:
        update(profile={"operation outcome unknown: invalid field": "value"})
    assert bad_field.value.status_code == 400
    saved = update()
    assert saved["document_sync"]["path"] == path.name
    assert saved["document_sync"]["changed"] is True
    assert saved["document_sync"]["operation_id"]
    assert "新内容" in path.read_text(encoding="utf-8")
    with pytest.raises(HTTPException) as stale:
        update()
    assert stale.value.status_code == 409
    assert stale.value.detail["code"] == "revision_conflict"
    same = update(saved["revision_id"])
    assert same["revision_id"] == saved["revision_id"]
    assert same["document_sync"] == {
        "path": None, "changed": False, "operation_id": None, "chapter_revision_id": None,
    }


def test_profile_patch_rejects_missing_or_ambiguous_source(linked_profile):
    path, update = linked_profile
    original = path.read_text(encoding="utf-8")
    path.unlink()
    with pytest.raises(HTTPException) as missing:
        update()
    assert missing.value.status_code == 409
    assert missing.value.detail["code"] == "story_document_source_conflict"
    assert not path.exists()
    duplicated = original + "\n" + original
    path.write_text(duplicated, encoding="utf-8")
    with pytest.raises(HTTPException) as ambiguous:
        update()
    assert ambiguous.value.status_code == 409
    assert ambiguous.value.detail["code"] == "story_document_source_conflict"
    assert path.read_text(encoding="utf-8") == duplicated
    path.write_text(original, encoding="utf-8")
    assert update()["document_sync"]["changed"] is True
