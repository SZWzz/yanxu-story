import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_world_rule_profile_is_project_scoped_and_keeps_summary_separate(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    rule = alpha.create_entity(kind="world_rule", name="灵气规则", summary="简介内容")
    foreign_rule = beta.create_entity(kind="world_rule", name="灵气规则")

    assert alpha.get_world_rule_profile(rule["id"]) == {
        "entity_id": rule["id"],
        "profile": {},
        "revision_id": rule["revision_id"],
    }

    saved = alpha.update_world_rule_profile(
        rule["id"],
        {
            "scope": "  示例世界  ",
            "conditions": "灵气潮汐低落时",
            "effect": "术法威力下降",
            "limits_exceptions": "古阵不受影响",
        },
        expected_revision_id=rule["revision_id"],
    )

    assert saved["profile"] == {
        "scope": "示例世界",
        "conditions": "灵气潮汐低落时",
        "effect": "术法威力下降",
        "limits_exceptions": "古阵不受影响",
    }
    assert saved["revision_id"] != rule["revision_id"]
    assert alpha.get_entity(rule["id"])["summary"] == "简介内容"
    assert beta.get_world_rule_profile(foreign_rule["id"])["profile"] == {}
    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_world_rule_profile(foreign_rule["id"])


def test_world_rule_profile_rejects_other_kinds_unknown_fields_and_invalid_text(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    rule = store.create_entity(kind="world_rule", name="灵气规则")
    person = store.create_entity(kind="character", name="示例人物")

    with pytest.raises(StoryStateError, match="world_rule"):
        store.get_world_rule_profile(person["id"])
    with pytest.raises(StoryStateError, match="unsupported world rule profile field"):
        store.update_world_rule_profile(
            rule["id"], {"event_timeline": "不能混进规则设定"}, expected_revision_id=rule["revision_id"]
        )
    with pytest.raises(StoryStateError, match="must be text"):
        store.update_world_rule_profile(
            rule["id"], {"scope": ["示例世界"]}, expected_revision_id=rule["revision_id"]
        )
    with pytest.raises(StoryStateError, match="at most 2000"):
        store.update_world_rule_profile(
            rule["id"], {"effect": "效" * 2001}, expected_revision_id=rule["revision_id"]
        )


def test_world_rule_profile_uses_revision_cas_and_empty_profile_clears_row(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    rule = store.create_entity(kind="world_rule", name="灵气规则")
    saved = store.update_world_rule_profile(
        rule["id"], {"scope": "示例世界"}, expected_revision_id=rule["revision_id"]
    )

    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_world_rule_profile(
            rule["id"], {"effect": "过期修改"}, expected_revision_id=rule["revision_id"]
        )

    cleared = store.update_world_rule_profile(
        rule["id"], {"scope": "  "}, expected_revision_id=saved["revision_id"]
    )
    assert cleared["profile"] == {}
    assert cleared["revision_id"] != saved["revision_id"]
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT entity_id FROM story_world_rule_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall()
    assert rows == []


def test_deleting_world_rule_cascades_only_its_profile(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    first = store.create_entity(kind="world_rule", name="灵气规则")
    second = store.create_entity(kind="world_rule", name="术法规则")
    first_profile = store.update_world_rule_profile(
        first["id"], {"scope": "示例世界"}, expected_revision_id=first["revision_id"]
    )
    store.update_world_rule_profile(
        second["id"], {"scope": "上界"}, expected_revision_id=second["revision_id"]
    )

    store.delete_entity(first["id"], expected_revision_id=first_profile["revision_id"])

    with store._connect() as connection:
        rows = connection.execute(
            "SELECT entity_id FROM story_world_rule_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall()
    assert [row[0] for row in rows] == [second["id"]]
