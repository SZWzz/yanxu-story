import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_character_profile_is_project_scoped_revisioned_and_keeps_summary_separate(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    person = alpha.create_entity(kind="character", name="示例人物", summary="总体简介")
    foreign_person = beta.create_entity(kind="character", name="示例人物")
    location = alpha.create_entity(kind="place", name="示例世界")

    profile = alpha.get_character_profile(person["id"])
    assert profile == {
        "entity_id": person["id"],
        "profile": {},
        "revision_id": person["revision_id"],
    }

    saved = alpha.update_character_profile(
        person["id"],
        {"gender": " 女 ", "appearance": "银发", "personality": " 冷静 ", "background": "   "},
        expected_revision_id=person["revision_id"],
    )
    assert saved["profile"] == {"gender": "女", "appearance": "银发", "personality": "冷静"}
    assert saved["revision_id"] != person["revision_id"]
    assert alpha.get_entity(person["id"])["summary"] == "总体简介"
    assert beta.get_character_profile(foreign_person["id"])["profile"] == {}

    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        alpha.update_character_profile(
            person["id"], {"goals": "旧版本"}, expected_revision_id=person["revision_id"]
        )
    with pytest.raises(StoryStateError, match="character"):
        alpha.get_character_profile(location["id"])
    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_character_profile(foreign_person["id"])


def test_character_profile_validates_fields_and_deletes_an_empty_profile_row(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    saved = store.update_character_profile(
        person["id"], {"personality": "克制"}, expected_revision_id=person["revision_id"]
    )

    with pytest.raises(StoryStateError, match="unsupported character profile field"):
        store.update_character_profile(
            person["id"], {"event_timeline": "不能放进人物档案"}, expected_revision_id=saved["revision_id"]
        )
    with pytest.raises(StoryStateError, match="at most 2000"):
        store.update_character_profile(
            person["id"], {"appearance": "外貌" * 1001}, expected_revision_id=saved["revision_id"]
        )
    with pytest.raises(StoryStateError, match="must be text"):
        store.update_character_profile(
            person["id"], {"goals": ["目标"]}, expected_revision_id=saved["revision_id"]
        )

    cleared = store.update_character_profile(
        person["id"], {"personality": "  "}, expected_revision_id=saved["revision_id"]
    )
    assert cleared["profile"] == {}
    assert cleared["revision_id"] != saved["revision_id"]


def test_deleting_character_cascades_only_its_profile(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    first = store.create_entity(kind="character", name="示例人物")
    second = store.create_entity(kind="character", name="苏荷")
    first_profile = store.update_character_profile(
        first["id"], {"appearance": "银发"}, expected_revision_id=first["revision_id"]
    )
    store.update_character_profile(
        second["id"], {"appearance": "黑发"}, expected_revision_id=second["revision_id"]
    )

    store.delete_entity(first["id"], expected_revision_id=first_profile["revision_id"])

    with store._connect() as connection:
        remaining = connection.execute(
            "SELECT entity_id FROM story_entity_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall()
    assert [row[0] for row in remaining] == [second["id"]]
