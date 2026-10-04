import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore
from backend.story_object_profile_rules import normalize_object_profile


def test_object_and_item_keep_their_ids_and_share_project_scoped_object_profiles(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    object_entity = alpha.create_entity(kind="object", name="镇魂铃", summary="能安定灵识的古铃")
    item_entity = alpha.create_entity(kind="item", name="旧钥匙", summary="打开北塔的铜钥匙")
    foreign = beta.create_entity(kind="item", name="旧钥匙")

    object_profile = alpha.update_object_profile(
        object_entity["id"],
        {"category": "法器", "appearance_material": "青铜铃身，刻有潮纹", "function": "安定灵识"},
        expected_revision_id=object_entity["revision_id"],
    )
    item_profile = alpha.update_object_profile(
        item_entity["id"],
        {"category": "钥匙", "appearance_material": "铜制", "limits_cost": "只能开启北塔旧锁"},
        expected_revision_id=item_entity["revision_id"],
    )

    assert object_profile["entity_id"] == object_entity["id"]
    assert item_profile["entity_id"] == item_entity["id"]
    assert alpha.get_object_profile(object_entity["id"])["profile"]["function"] == "安定灵识"
    assert alpha.get_object_profile(item_entity["id"])["profile"]["limits_cost"] == "只能开启北塔旧锁"
    assert alpha.get_entity(object_entity["id"])["kind"] == "object"
    assert alpha.get_entity(item_entity["id"])["kind"] == "item"
    assert beta.get_object_profile(foreign["id"])["profile"] == {}
    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_object_profile(foreign["id"])


def test_object_profile_rejects_other_kinds_stale_revisions_and_clears_empty_rows(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    object_entity = store.create_entity(kind="object", name="镇魂铃")
    world = store.create_entity(kind="world", name="示例世界")
    with pytest.raises(StoryStateError, match="object profile"):
        store.get_object_profile(world["id"])

    saved = store.update_object_profile(
        object_entity["id"], {"function": "安定灵识"}, expected_revision_id=object_entity["revision_id"]
    )
    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_object_profile(
            object_entity["id"], {}, expected_revision_id=object_entity["revision_id"]
        )
    store.update_object_profile(object_entity["id"], {}, expected_revision_id=saved["revision_id"])
    with store._connect() as connection:
        assert connection.execute(
            "SELECT entity_id FROM story_object_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall() == []


def test_object_profile_validation_rejects_unknown_fields_and_oversized_values():
    with pytest.raises(StoryStateError, match="unsupported object profile field"):
        normalize_object_profile({"owner_entity_id": "ent_character"})
    with pytest.raises(StoryStateError, match="appearance_material must be text"):
        normalize_object_profile({"appearance_material": ["青铜"]})
    with pytest.raises(StoryStateError, match="at most 2000 characters"):
        normalize_object_profile({"limits_cost": "代价" * 1001})
