"""A restored copy is editable independently, including its author documents and versions."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import main, project_backup_service
from backend.project_backup_service import _import_story_rows
from backend.story_commit_delta import DELTA_ENCODING, KEYFRAME_ENCODING, PLAIN_ENCODING, encode_full_snapshot
from backend.story_material_field_service import MaterialFieldService
from backend.story_state import StoryStateStore
from material_fixtures import material_notes
from test_story_plot import blueprint


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setitem(main.config["storage"], "notes_dir", str(tmp_path))
    with TestClient(main.app) as api:
        assert api.post("/api/story/projects", json={"project_id": "alpha", "name": "信鸥"}).is_success
        yield api


def _entity(client, name="苏咏", summary="岛上最后一名信使"):
    response = client.post(
        "/api/story/entities?project_id=alpha",
        json={"kind": "character", "name": name, "summary": summary},
    )
    assert response.is_success, response.text
    return response.json()


def _copy(client, project="alpha", name="校样"):
    archive = client.post("/api/story/backups", params={"project_id": project}, json={})
    assert archive.is_success, archive.text
    result = client.post(
        "/api/story/backups/restore",
        params={"project_id": project},
        json={"path": archive.json()["path"], "target_name": name},
    )
    assert result.is_success, result.text
    return result.json()["restored_project_id"]


def _note(client, project, path="人物.md"):
    response = client.get("/api/notes/" + path, params={"project_id": project})
    assert response.is_success, response.text
    return response.json()["content"]


def _edit(client, project, entity, summary):
    response = client.patch(
        "/api/story/entities/" + entity["id"],
        params={"project_id": project},
        json={"summary": summary, "expected_revision_id": entity["revision_id"]},
    )
    assert response.is_success, response.text
    return response.json()


def _first(client, project):
    return client.get("/api/story/entities", params={"project_id": project}).json()["entities"][0]


def test_copy_entity_updates_the_existing_marker_without_changing_handwritten_text(client):
    original = _entity(client)
    before = _note(client, "alpha")
    source_marker = f"<!-- storyide:entity:{original['id']} -->"
    assert source_marker in before
    literal = "手写 " + original["id"] + "\n" + source_marker + "\n"
    assert client.post(
        "/api/notes/第一章.md?project_id=alpha",
        json={"content": literal, "if_absent": True, "operation_id": "hand-written"},
    ).is_success
    copy = _copy(client)
    person = _first(client, copy)
    assert person["id"] != original["id"]
    updated = _edit(client, copy, person, "岛外的收信人")
    assert updated["document_sync"]["changed"]
    document = _note(client, copy)
    assert document.count("### 苏咏") == 1
    assert document.count(f"<!-- storyide:entity:{person['id']} -->") == 1
    assert source_marker not in document
    assert "岛外的收信人" in document and "岛上最后一名信使" not in document
    assert _note(client, copy, "第一章.md") == literal
    assert _note(client, "alpha") == before
    assert _first(client, "alpha")["summary"] == original["summary"]


def test_copy_diffs_and_restores_compressed_versions_without_touching_the_original(client, tmp_path):
    person = _entity(client, summary="alpha")
    store = StoryStateStore(tmp_path, project_id="alpha")
    first = store.create_commit(message="登岛")
    person = _edit(client, "alpha", person, "离岛")
    second = store.create_commit(message="乘船")
    with store._connect() as connection:
        row = connection.execute("SELECT snapshot_encoding FROM story_commits WHERE id = ?", (second["id"],)).fetchone()
        assert row["snapshot_encoding"] == DELTA_ENCODING
    before = store.get_commit(first["id"])["snapshot"]
    copy = _copy(client)
    restored = StoryStateStore(tmp_path, project_id=copy)
    copied = {row["message"]: row for row in restored.list_commits_page()["commits"]}
    a, b = copied["登岛"]["id"], copied["乘船"]["id"]
    assert a != first["id"] and b != second["id"]
    comparison = client.get(f"/api/story/commits/{a}/diff", params={"project_id": copy, "target_commit_id": b})
    assert comparison.is_success, comparison.text
    assert comparison.json()["entities"]["changed"]
    assert restored.diff_commit(b)["entities"]["changed"] == []
    current_id = _first(client, copy)["id"]
    snapshot = restored.get_commit(a)["snapshot"]
    assert snapshot["project"]["id"] == copy
    assert snapshot["entities"][0]["id"] == current_id
    assert snapshot["entities"][0]["summary"] == "alpha"
    assert snapshot["entities"][0]["metadata"]["story_rule_source"]["entry_key"] == "entity:" + current_id
    restored.restore_commit(a)
    assert _first(client, copy)["summary"] == "alpha"
    assert _first(client, "alpha")["summary"] == "离岛"
    assert store.get_commit(first["id"])["snapshot"] == before


def test_copy_keeps_publication_and_drafting_cadence_but_owns_its_settings(client, tmp_path):
    source = StoryStateStore(tmp_path, project_id="alpha")
    saved = source.update_project(
        publication={"title": "羽信", "author": "潮生", "description": "逆风而来的信", "language": "zh-TW"},
        drafting_cadence_mode="continuous_draft",
    )
    copy = _copy(client)
    target = StoryStateStore(tmp_path, project_id=copy)
    settings = target.get_project()
    assert settings["name"] == "校样"
    assert settings["publication"] == saved["publication"]
    assert settings["drafting_cadence_mode"] == "continuous_draft"
    assert settings["onboarding_instance"] != saved["onboarding_instance"]
    target.update_project(publication={"title": "再版"})
    assert source.get_project()["publication"] == saved["publication"]


def test_plain_version_copied_to_an_empty_vault_rebinds_even_without_id_collisions(tmp_path):
    source = StoryStateStore(tmp_path / "before", project_id="alpha")
    source.get_project()
    source.create_entity(kind="character", name="苏咏", summary="alpha")
    checkpoint = source.create_commit(message="初稿")
    snapshot = source.get_commit(checkpoint["id"])["snapshot"]
    with source._connect() as connection:
        connection.execute(
            "UPDATE story_commits SET snapshot_json=?, snapshot_encoding=? WHERE id=?",
            (json.dumps(snapshot, ensure_ascii=False), PLAIN_ENCODING, checkpoint["id"]),
        )
    target = StoryStateStore(tmp_path / "after", project_id="beta")
    target.get_project()
    _import_story_rows(source.db_path, target.db_path, source_project_id="alpha", target_project_id="beta")
    assert target.diff_commit(checkpoint["id"])["entities"]["changed"] == []
    assert target.get_commit(checkpoint["id"])["snapshot"]["entities"][0]["summary"] == "alpha"


def test_repeated_restores_never_replace_another_copy_when_the_suffix_repeats(tmp_path, monkeypatch):
    original = StoryStateStore(tmp_path, project_id="alpha")
    original.create_project(project_id="alpha", name="初稿")
    original.create_entity(kind="character", name="信使")
    original.create_commit(message="相遇")
    # Both copies happen to draw the same six-character import suffix.
    monkeypatch.setattr(project_backup_service, "uuid", SimpleNamespace(uuid4=lambda: SimpleNamespace(hex="1234abcd")))
    copies = []
    for copy_id in ("beta", "gamma"):
        target = StoryStateStore(tmp_path, project_id=copy_id)
        target.create_project(project_id=copy_id, name=copy_id)
        _import_story_rows(original.db_path, target.db_path, source_project_id="alpha", target_project_id=copy_id)
        copies.append(target)
    identities = set()
    for store in (original, *copies):
        assert [person["name"] for person in store.list_entities()] == ["信使"]
        record_id = store.list_entities()[0]["id"]
        identities.add(record_id)
        version, = store.list_commits()
        assert store.get_commit(version["id"])["snapshot"]["entities"][0]["id"] == record_id
    assert len(identities) == 3


def test_material_links_are_rebound_without_replacing_the_authors_literal_ids(client, tmp_path):
    original = _entity(client)
    key = original["id"]
    linked = (
        f"自留说明 {key}\n<!-- storyide:material_extension:{key} -->\n"
        f"### 信使条目\n- 条目ID：{key}\n- 资料类型ID：custom\n- 属性值：{key}\n"
    )
    field = f"<!-- storyide:material_field:field_a -->\n### 记号\n- 私有归属：{key}\n"
    for path, text in (("自定义资料.md", linked), ("资料扩展.md", field)):
        assert client.post(
            "/api/notes/" + path + "?project_id=alpha",
            json={"content": text, "if_absent": True, "operation_id": "doc-" + str(len(text))},
        ).is_success
    copy = _copy(client)
    copied_key = _first(client, copy)["id"]
    expected = linked.replace(f"extension:{key}", f"extension:{copied_key}").replace(
        "条目ID：" + key, "条目ID：" + copied_key
    )
    assert _note(client, copy, "自定义资料.md") == expected
    assert _note(client, copy, "资料扩展.md") == field.replace(key, copied_key)
    assert _note(client, "alpha", "自定义资料.md") == linked


def test_a_second_copy_keeps_reference_fields_blueprints_and_tags_local(client, tmp_path):
    original = StoryStateStore(tmp_path, project_id="alpha")
    person = _entity(client, "信使")
    recipient = _entity(client, "收信人")
    fields = MaterialFieldService(original, material_notes(tmp_path, ".storyide/projects/alpha/notes"))
    reference = fields.create_field("builtin:character", "收信人", "reference")["id"]
    literal = fields.create_field("builtin:character", "落款", "text")["id"]
    fields.write_values(
        person["id"], {reference: recipient["id"], literal: recipient["id"]}, person["revision_id"]
    )
    chapter = original.create_chapter(title="信鸥", note_path="信鸥.md")
    blueprint(original, chapter["id"], participants=[person["id"]])
    version = original.create_commit(message="发信")
    original.create_commit_tag(version["id"], name="付印")
    source = original
    for name in ("一校", "二校"):
        copy = _copy(client, source.project_id, name)
        source = StoryStateStore(tmp_path, project_id=copy)
        by_name = {item["name"]: item["id"] for item in source.list_entities()}
        reader = MaterialFieldService(source, tmp_path / ".storyide" / "projects" / copy / "notes")
        values = reader.read_values(by_name["信使"])
        text = _note(client, copy, "自定义资料.md")
        assert "- 属性类型：reference\n- 属性值：" + by_name["收信人"] in text
        assert "- 属性类型：text\n- 属性值：" + recipient["id"] in text
        assert values["references"][reference] == {"target_entity_id": by_name["收信人"], "status": "active"}
        assert values["values"][reference] == by_name["收信人"]
        assert values["values"][literal] == recipient["id"]
        chapter_id = source.list_chapters()[0]["id"]
        current = source.blueprint_service().current("chapter:" + chapter_id)
        assert current["content"]["participant_entity_ids"] == [by_name["信使"]]
        tag = source.list_commit_tags()[0]
        assert tag["name"] == "付印" and tag["commit_id"] != version["id"]
        diff = source.diff_commit(tag["commit_id"])
        for key in ("blueprint_heads", "material_values", "entities"):
            assert not any(diff[key].values()), key
        snapshot = source.get_commit(tag["commit_id"])["snapshot"]
        assert json.loads(snapshot["blueprint_revisions"][0]["content_json"])["participant_entity_ids"] == [by_name["信使"]]
        source.restore_commit(tag["commit_id"])
        reloaded = reader.read_values(by_name["信使"])
        assert reloaded["values"] == values["values"]
    assert fields.read_values(person["id"])["values"][reference] == recipient["id"]


def test_a_copy_keeps_aliases_and_authored_notes_even_if_they_look_like_ids(client, tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    token = _entity(client)["id"]
    store.create_entity(kind="object", name="编号", aliases=[token], metadata={"memo": token, "entity_id": token})
    version = store.create_commit(message="标号")
    target = StoryStateStore(tmp_path, project_id=_copy(client))
    obj = target.list_entities(kind="object")[0]
    assert obj["aliases"] == [token]
    assert obj["metadata"]["memo"] == token
    assert obj["metadata"]["entity_id"] == target.list_entities(kind="character")[0]["id"]
    copied = target.list_commits_page()["commits"][0]
    assert copied["id"] != version["id"]
    assert not any(target.diff_commit(copied["id"])["entities"].values())


@pytest.mark.parametrize("wrong_project", [{"id": "foreign"}, "broken"])
def test_an_invalid_snapshot_aborts_the_copy_without_leaving_a_ghost(client, tmp_path, wrong_project):
    store = StoryStateStore(tmp_path, project_id="alpha")
    _entity(client)
    version = store.create_commit(message="初稿")
    snapshot = store.get_commit(version["id"])["snapshot"]
    snapshot["project"] = wrong_project
    with store._connect() as db:
        db.execute(
            "UPDATE story_commits SET snapshot_json=?, snapshot_encoding=? WHERE id=?",
            (encode_full_snapshot(snapshot), KEYFRAME_ENCODING, version["id"]),
        )
    archive = client.post("/api/story/backups?project_id=alpha", json={})
    assert archive.is_success
    before = client.get("/api/story/projects").json()["projects"]
    result = client.post(
        "/api/story/backups/restore?project_id=alpha", json={"path": archive.json()["path"], "target_name": "校样"},
    )
    assert result.status_code in {400, 422}, result.text
    assert client.get("/api/story/projects").json()["projects"] == before
    assert _first(client, "alpha")["name"] == "苏咏"
