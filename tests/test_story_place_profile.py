import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_place_and_location_keep_their_ids_and_store_separate_project_scoped_profiles(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    place = alpha.create_entity(kind="place", name="雾港", summary="海雾笼罩的港城")
    location = alpha.create_entity(kind="location", name="旧灯塔", summary="港口北侧的灯塔")
    foreign = beta.create_entity(kind="location", name="旧灯塔")

    place_profile = alpha.update_place_profile(
        place["id"], {"place_type": "港城", "environment": "常年海雾", "notable_features": "退潮时显露的石阶"},
        expected_revision_id=place["revision_id"],
    )
    location_profile = alpha.update_place_profile(
        location["id"], {"place_type": "灯塔", "access_limits": "仅守塔人可进入"},
        expected_revision_id=location["revision_id"],
    )

    assert place_profile["entity_id"] == place["id"]
    assert location_profile["entity_id"] == location["id"]
    assert alpha.get_place_profile(place["id"])["profile"]["environment"] == "常年海雾"
    assert alpha.get_place_profile(location["id"])["profile"]["access_limits"] == "仅守塔人可进入"
    assert alpha.get_entity(location["id"])["kind"] == "location"
    assert beta.get_place_profile(foreign["id"])["profile"] == {}
    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_place_profile(foreign["id"])


def test_place_profile_rejects_other_kinds_and_stale_revisions(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    place = store.create_entity(kind="place", name="雾港")
    world = store.create_entity(kind="world", name="示例世界")
    with pytest.raises(StoryStateError, match="place profile"):
        store.get_place_profile(world["id"])
    saved = store.update_place_profile(
        place["id"], {"environment": "常年海雾"}, expected_revision_id=place["revision_id"]
    )
    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_place_profile(place["id"], {}, expected_revision_id=place["revision_id"])
    store.update_place_profile(place["id"], {}, expected_revision_id=saved["revision_id"])
    with store._connect() as connection:
        assert connection.execute(
            "SELECT entity_id FROM story_place_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall() == []
