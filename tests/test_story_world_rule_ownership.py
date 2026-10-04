import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_world_rule_owner_is_optional_project_scoped_and_cas_protected(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    world = alpha.create_entity(kind="world", name="示例世界")
    foreign_world = beta.create_entity(kind="world", name="镜界")
    rule = alpha.create_entity(kind="world_rule", name="灵气规则")

    assert alpha.get_world_rule_owner(rule["id"]) == {
        "rule_id": rule["id"], "owner_world_id": None, "owner_world": None,
        "revision_id": rule["revision_id"],
    }
    with pytest.raises(StoryStateError, match="same project"):
        alpha.set_world_rule_owner(
            rule["id"], foreign_world["id"], expected_revision_id=rule["revision_id"]
        )

    bound = alpha.set_world_rule_owner(
        rule["id"], world["id"], expected_revision_id=rule["revision_id"]
    )
    assert bound["owner_world_id"] == world["id"]
    assert bound["owner_world"]["name"] == "示例世界"
    assert bound["revision_id"] != rule["revision_id"]
    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        alpha.set_world_rule_owner(
            rule["id"], None, expected_revision_id=rule["revision_id"]
        )

    unbound = alpha.set_world_rule_owner(
        rule["id"], None, expected_revision_id=bound["revision_id"]
    )
    assert unbound["owner_world_id"] is None


def test_world_cannot_be_deleted_while_rules_are_bound_and_rule_delete_cleans_owner(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    world = store.create_entity(kind="world", name="示例世界")
    rule = store.create_entity(kind="world_rule", name="灵气规则")
    bound = store.set_world_rule_owner(
        rule["id"], world["id"], expected_revision_id=rule["revision_id"]
    )

    with pytest.raises(StoryRevisionError, match="world_has_rules"):
        store.delete_entity(world["id"], expected_revision_id=world["revision_id"])

    store.delete_entity(rule["id"], expected_revision_id=bound["revision_id"])
    store.delete_entity(world["id"], expected_revision_id=world["revision_id"])


def test_world_rule_list_returns_only_rules_owned_by_that_world(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    world = alpha.create_entity(kind="world", name="示例世界")
    other_world = alpha.create_entity(kind="world", name="镜界")
    first = alpha.create_entity(kind="world_rule", name="灵气", summary="灵气会衰减")
    second = alpha.create_entity(kind="world_rule", name="境界", summary="修行分九境")
    unbound = alpha.create_entity(kind="world_rule", name="无主规则")
    foreign_world = beta.create_entity(kind="world", name="异界")
    foreign_rule = beta.create_entity(kind="world_rule", name="异界规则")
    alpha.set_world_rule_owner(first["id"], world["id"], expected_revision_id=first["revision_id"])
    alpha.set_world_rule_owner(second["id"], world["id"], expected_revision_id=second["revision_id"])
    alpha.set_world_rule_owner(unbound["id"], other_world["id"], expected_revision_id=unbound["revision_id"])
    beta.set_world_rule_owner(foreign_rule["id"], foreign_world["id"], expected_revision_id=foreign_rule["revision_id"])

    page = alpha.list_world_rules_for_world(world["id"], limit=1, offset=0)

    assert page == {
        "world_id": world["id"],
        "rules": [{"id": second["id"], "name": "境界", "summary": "修行分九境"}],
        "has_more": True,
    }
    assert alpha.list_world_rules_for_world(world["id"], limit=1, offset=1)["rules"] == [
        {"id": first["id"], "name": "灵气", "summary": "灵气会衰减"},
    ]
    with pytest.raises(StoryStateError, match="world"):
        alpha.list_world_rules_for_world(foreign_world["id"])
