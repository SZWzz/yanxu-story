from fastapi.testclient import TestClient
import pytest

from backend import main
from backend.story_documents import ChapterDocumentAdapter
from backend.story_semantics import (
    SemanticError,
    analyze_story_document,
    find_story_references,
    preview_refactor,
)
from backend.story_state import StoryStateStore


def test_semantic_service_only_resolves_explicit_links_and_keeps_project_scope(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    hero = store.create_entity(
        kind="character",
        name="顾宁",
        aliases=["阿宁"],
    )
    first = store.create_entity(kind="place", name="灯塔一号")
    second = store.create_entity(kind="place", name="灯塔二号", aliases=["灯塔"])
    chapter = store.create_chapter(note_path="第一章.md", title="第一章")

    result = analyze_story_document(
        store,
        chapter["id"],
        "顾宁走进灯塔。[[%s|顾宁]] [[阿宁]] [[不存在]] [[灯塔]]" % hero["id"],
    )

    assert result["snapshot"]["project_id"] == "alpha"
    assert result["snapshot"]["chapter_id"] == chapter["id"]
    assert [reference["state"] for reference in result["references"]] == [
        "confirmed",
        "confirmed",
        "unresolved",
        "confirmed",
    ]
    assert result["references"][0]["entity_id"] == hero["id"]
    assert result["references"][1]["entity_id"] == hero["id"]
    assert result["references"][3]["entity_id"] == second["id"]
    assert "顾宁" not in {reference["target"] for reference in result["references"]}
    assert result["diagnostics"][0]["code"] == "unresolved_reference"

    # A different project cannot resolve an id from alpha, even in the same
    # SQLite file and vault.
    beta = StoryStateStore(tmp_path, project_id="beta")
    beta_chapter = beta.create_chapter(note_path="第一章.md", title="第一章")
    beta_result = analyze_story_document(beta, beta_chapter["id"], f"[[{hero['id']}]]")
    assert beta_result["references"][0]["state"] == "unresolved"


def test_semantic_service_reports_ambiguous_aliases_and_preview_is_not_a_write(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    left = store.create_entity(kind="character", name="顾宁")
    right = store.create_entity(kind="character", name="宁顾", aliases=["顾宁"])
    chapter = store.create_chapter(note_path="第二章.md", title="第二章")
    text = f"[[{left['id']}|顾宁]] [[{right['id']}]] [[顾宁]] 顾宁"

    result = analyze_story_document(store, chapter["id"], text)
    assert result["references"][2]["state"] == "ambiguous"
    assert result["diagnostics"][0]["code"] == "ambiguous_reference"

    preview = preview_refactor(
        store,
        chapter["id"],
        text,
        entity_id=left["id"],
        replacement="新名字",
    )
    assert preview["status"] == "preview"
    assert preview["project_id"] == "alpha"
    assert len(preview["changes"]) == 1
    assert preview["changes"][0]["replacement"] == f"[[{left['id']}|新名字]]"
    assert preview["text"] == text

    with pytest.raises(SemanticError, match="entity not found"):
        preview_refactor(store, chapter["id"], text, entity_id="ent_other", replacement="x")


def test_semantic_api_uses_current_story_app_and_project_boundary(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    client = TestClient(main.app)
    assert client.post(
        "/api/story/projects",
        json={"project_id": "alpha", "name": "中文故事"},
    ).status_code == 200
    entity = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": "顾宁"},
    ).json()
    chapter = client.post(
        "/api/story/chapters?project_id=alpha",
        json={"note_path": "第一章.md", "content": f"[[{entity['id']}|顾宁]]"},
    ).json()

    response = client.get(
        f"/api/story/chapters/{chapter['id']}/semantic",
        params={"project_id": "alpha"},
    )
    assert response.status_code == 200
    assert response.json()["references"][0]["state"] == "confirmed"
    assert response.json()["snapshot"]["project_id"] == "alpha"

    preview = client.post(
        "/api/story/semantic/refactor/preview?project_id=alpha",
        json={
            "chapter_id": chapter["id"],
            "entity_id": entity["id"],
            "replacement": "宁宁",
        },
    )
    assert preview.status_code == 200
    assert preview.json()["changes"][0]["replacement"].endswith("宁宁]]")

    applied = client.post(
        "/api/story/semantic/refactor/apply?project_id=alpha",
        json={
            "chapter_id": chapter["id"],
            "entity_id": entity["id"],
            "replacement": "宁宁",
            "expected_revision_id": chapter["current_revision_id"],
            "input_fingerprint": preview.json()["input_fingerprint"],
        },
    )
    assert applied.status_code == 200
    assert applied.json()["chapter"]["content"].endswith("宁宁]]")

    references = client.get(
        "/api/story/semantic/references",
        params={"project_id": "alpha", "entity_id": entity["id"]},
    )
    assert references.status_code == 200
    assert references.json()["references"][0]["chapter_id"] == chapter["id"]

    assert client.get(
        f"/api/story/chapters/{chapter['id']}/semantic",
        params={"project_id": "beta"},
    ).status_code == 404


def test_semantic_refactor_apply_is_revision_and_fingerprint_guarded(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="顾宁")
    chapter = store.create_chapter(note_path="第三章.md", title="第三章")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.update(
        chapter["id"],
        expected_revision_id=chapter["current_revision_id"],
        content=f"[[{entity['id']}|顾宁]]",
        content_supplied=True,
    )
    preview = preview_refactor(
        store,
        chapter["id"],
        chapter["content"],
        entity_id=entity["id"],
        replacement="宁宁",
    )

    from backend.story_semantics import apply_refactor

    updated = apply_refactor(
        store,
        adapter,
        chapter["id"],
        entity_id=entity["id"],
        replacement="宁宁",
        expected_revision_id=chapter["current_revision_id"],
        expected_input_fingerprint=preview["input_fingerprint"],
    )
    assert updated["status"] == "applied"
    assert updated["chapter"]["current_revision_id"] != chapter["current_revision_id"]
    assert updated["chapter"]["content"] == f"[[{entity['id']}|宁宁]]"

    with pytest.raises(SemanticError, match="stale semantic preview"):
        apply_refactor(
            store,
            adapter,
            chapter["id"],
            entity_id=entity["id"],
            replacement="顾宁",
            expected_revision_id=chapter["current_revision_id"],
            expected_input_fingerprint="stale",
        )


def test_semantic_reference_search_scans_only_the_current_project_chapters(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="顾宁")
    first = store.create_chapter(note_path="第一章.md", title="第一章")
    second = store.create_chapter(note_path="第二章.md", title="第二章")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    adapter.update(
        first["id"],
        content=f"[[{entity['id']}]]",
        content_supplied=True,
        expected_revision_id=first["current_revision_id"],
    )
    adapter.update(
        second["id"],
        content=f"普通文本，不自动链接。[[{entity['id']}|顾宁]]",
        content_supplied=True,
        expected_revision_id=second["current_revision_id"],
    )
    references = find_story_references(store, entity["id"])
    assert [item["chapter_id"] for item in references] == [first["id"], second["id"]]
    assert all(item["project_id"] == "alpha" for item in references)
def test_reference_search_offset_continues_where_limit_stopped(tmp_path):
    """可核引用是逐章抽出来的：`offset` 让"先判范围再截断"能往后走，被挡那一章的指认不占名额。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    entity = store.create_entity(kind="character", name="顾宁")
    first = store.create_chapter(note_path="第一章.md", title="第一章")
    second = store.create_chapter(note_path="第二章.md", title="第二章")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    for chapter in (first, second):
        adapter.update(
            chapter["id"],
            content=f"[[{entity['id']}|顾宁]]",
            content_supplied=True,
            expected_revision_id=chapter["current_revision_id"],
        )

    every = [item["chapter_id"] for item in find_story_references(store, entity["id"])]
    assert every == [first["id"], second["id"]]
    assert [item["chapter_id"] for item in find_story_references(store, entity["id"], limit=1)] == [first["id"]]
    assert [
        item["chapter_id"]
        for item in find_story_references(store, entity["id"], limit=1, offset=1)
    ] == [second["id"]]
    assert find_story_references(store, entity["id"], limit=2, offset=len(every)) == []

    with pytest.raises(SemanticError, match="offset"):
        find_story_references(store, entity["id"], offset=-1)
