"""A restore preview must include the author's changes even when rows have composite keys."""

from backend.story_material_field_service import MaterialFieldService
from backend.story_material_preferences import MaterialPreferencesService
from backend.story_state import StoryStateStore
from material_fixtures import material_notes, material_store
from test_story_plot import blueprint


def test_adopted_chapter_blueprint_is_visible_on_current_and_saved_comparisons(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="信鸥")
    chapter_id = store.create_chapter(note_path="第一章.md", title="渡口")["id"]
    before = store.create_commit(message="采用前")
    blueprint(store, chapter_id)
    after = store.create_commit(message="采用后")
    for target in (None, after["id"]):
        diff = store.diff_commit(before["id"], target_commit_id=target)
        rows = diff["blueprint_heads"]["added"] + [item["after"] for item in diff["blueprint_heads"]["changed"]]
        assert len(rows) == 1
        assert rows[0]["id"] == rows[0]["scope_key"] == "chapter:" + chapter_id
        assert rows[0]["chapter_id"] == chapter_id
        assert rows[0]["current_revision_id"]
    assert not any(store.diff_commit(after["id"])["blueprint_heads"].values())


def test_diff_includes_only_actual_profile_preferences_and_field_changes(tmp_path):
    store = material_store(tmp_path)
    person = store.create_entity(kind="character", name="苏咏")
    other = store.create_entity(kind="character", name="苏晓")
    fields = MaterialFieldService(store, material_notes(tmp_path))
    field = fields.create_field("builtin:character", "掌心记号", "text")
    for row in [person, other]:
        fields.write_values(row["id"], {field["id"]: "旧信"}, row["revision_id"])
    preferences = MaterialPreferencesService(store)
    before = store.create_commit(message="初见")
    store.update_character_profile(
        person["id"], {"speech_traits": "常用反问"}, expected_revision_id=store.get_entity(person["id"])["revision_id"]
    )
    fields.write_values(person["id"], {field["id"]: "新信"}, fields.read_values(person["id"])["revision_id"])
    original = preferences.read(person["id"])
    preferences.patch(
        person["id"], {"tags": ["主线", "岛民"]}, original["revision_id"],
        expected_collection_revision=original["collection_revision_id"],
    )
    diff = store.diff_commit(before["id"])
    assert [row["entity_id"] for row in diff["entity_profiles"]["added"]] == [person["id"]]
    assert diff["entity_profiles"]["added"][0]["speech_traits"] == "常用反问"
    assert {row["label"] for row in diff["material_tags"]["added"]} == {"主线", "岛民"}
    assert len(diff["material_values"]["changed"]) == 1
    updated = diff["material_values"]["changed"][0]["after"]
    assert updated["entity_id"] == person["id"]
    assert updated["field_label"] == "掌心记号"
    assert updated["value"] == "新信"
    assert not any(diff["material_fields"].values())
    after = store.create_commit(message="补记")
    assert not any(diff_row for key in ("material_values", "entity_profiles", "material_tags")
                   for diff_row in store.diff_commit(after["id"])[key].values())


def test_a_calendar_only_edit_is_not_described_as_unchanged(tmp_path):
    store = material_store(tmp_path)
    before = store.create_commit(message="初版")
    store.update_story_time_model(calendar_name="星历", era_name="初元", smallest_unit="日")
    diff = store.diff_commit(before["id"])
    assert diff["time_settings"]["changed"][0]["after"]["calendar_name"] == "星历"
    assert diff["entities"] == {"added": [], "changed": [], "removed": []}


def test_restoring_the_same_content_does_not_report_new_edits_for_fresh_lock_tokens(tmp_path):
    store = material_store(tmp_path)
    messenger = store.create_entity(kind="character", name="信使")
    reader = store.create_entity(kind="character", name="收信人")
    store.create_relationship(source_entity_id=messenger["id"], target_entity_id=reader["id"], relation_type="朋友")
    store.create_fact(subject_entity_id=reader["id"], predicate="住在", object_value="港口")
    store.create_thread(title="未寄出的信", entity_ids=[reader["id"]])
    store.create_chapter(title="来信", note_path="来信.md")
    version = store.create_commit(message="签收")
    store.restore_commit(version["id"])
    assert store.get_entity(messenger["id"])["revision_id"] != messenger["revision_id"]
    diff = store.diff_commit(version["id"])
    assert {
        name: {key for item in diff[name]["changed"] for key, value in item["after"].items()
               if item["before"].get(key) != value}
        for name in ("entities", "relationships", "facts", "threads", "chapters") if any(diff[name].values())
    } == {}
    assert not diff["project_changed"]
