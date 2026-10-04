import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_world_profile_is_project_scoped_revisioned_and_keeps_summary_separate(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    world = alpha.create_entity(kind="world", name="示例世界", summary="整部故事发生的世界")
    foreign_world = beta.create_entity(kind="world", name="示例世界")

    assert alpha.get_world_profile(world["id"]) == {
        "entity_id": world["id"],
        "profile": {},
        "revision_id": world["revision_id"],
    }

    saved = alpha.update_world_profile(
        world["id"],
        {"era_context": "灵气衰退时期", "geography": "九州围绕中州分布", "society": "宗门与王朝并立"},
        expected_revision_id=world["revision_id"],
    )

    assert saved["profile"] == {
        "era_context": "灵气衰退时期",
        "geography": "九州围绕中州分布",
        "society": "宗门与王朝并立",
    }
    assert saved["revision_id"] != world["revision_id"]
    assert alpha.get_entity(world["id"])["summary"] == "整部故事发生的世界"
    assert beta.get_world_profile(foreign_world["id"])["profile"] == {}
    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_world_profile(foreign_world["id"])


def test_world_profile_rejects_other_kinds_unknown_fields_and_invalid_text(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    world = store.create_entity(kind="world", name="示例世界")
    person = store.create_entity(kind="character", name="示例人物")

    with pytest.raises(StoryStateError, match="world profile"):
        store.get_world_profile(person["id"])
    with pytest.raises(StoryStateError, match="unsupported world profile field"):
        store.update_world_profile(
            world["id"], {"event_timeline": "不能放进世界档案"}, expected_revision_id=world["revision_id"]
        )
    with pytest.raises(StoryStateError, match="must be text"):
        store.update_world_profile(
            world["id"], {"geography": ["九州"]}, expected_revision_id=world["revision_id"]
        )
    with pytest.raises(StoryStateError, match="at most 2000"):
        store.update_world_profile(
            world["id"], {"society": "社" * 2001}, expected_revision_id=world["revision_id"]
        )


def test_world_profile_uses_revision_cas_and_deletes_an_empty_profile_row(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    world = store.create_entity(kind="world", name="示例世界")
    saved = store.update_world_profile(
        world["id"], {"era_context": "上古"}, expected_revision_id=world["revision_id"]
    )

    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_world_profile(
            world["id"], {"geography": "旧版本"}, expected_revision_id=world["revision_id"]
        )

    cleared = store.update_world_profile(
        world["id"], {"era_context": "  "}, expected_revision_id=saved["revision_id"]
    )
    assert cleared["profile"] == {}
    assert cleared["revision_id"] != saved["revision_id"]
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT entity_id FROM story_world_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall()
    assert rows == []


def test_world_profile_schema_is_idempotent_and_delete_cascades_only_its_rows(tmp_path):
    first = StoryStateStore(tmp_path, project_id="alpha")
    world_a = first.create_entity(kind="world", name="示例世界")
    world_b = first.create_entity(kind="world", name="灵界")
    saved_a = first.update_world_profile(
        world_a["id"], {"society": "宗门"}, expected_revision_id=world_a["revision_id"]
    )
    first.update_world_profile(
        world_b["id"], {"society": "城邦"}, expected_revision_id=world_b["revision_id"]
    )

    reopened = StoryStateStore(tmp_path, project_id="alpha")
    assert reopened.get_world_profile(world_b["id"])["profile"] == {"society": "城邦"}
    reopened.delete_entity(world_a["id"], expected_revision_id=saved_a["revision_id"])
    with reopened._connect() as connection:
        rows = connection.execute(
            "SELECT entity_id FROM story_world_profiles WHERE project_id = ?", (reopened.project_id,)
        ).fetchall()
    assert [row[0] for row in rows] == [world_b["id"]]
