import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_faction_profile_is_project_scoped_and_has_its_own_fields(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    faction = alpha.create_entity(kind="faction", name="逐日盟", summary="反对王朝垄断灵脉")
    foreign = beta.create_entity(kind="faction", name="逐日盟")

    saved = alpha.update_faction_profile(
        faction["id"],
        {"stance": "反对灵脉垄断", "goals": "开放九州灵脉", "influence": "西境诸城", "methods": "联络地方门派"},
        expected_revision_id=faction["revision_id"],
    )
    assert saved["profile"] == {
        "stance": "反对灵脉垄断", "goals": "开放九州灵脉", "influence": "西境诸城", "methods": "联络地方门派",
    }
    assert alpha.get_entity(faction["id"])["summary"] == "反对王朝垄断灵脉"
    assert beta.get_faction_profile(foreign["id"])["profile"] == {}
    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_faction_profile(foreign["id"])


def test_faction_profile_rejects_other_kinds_organization_structure_and_relation_ids(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    faction = store.create_entity(kind="faction", name="逐日盟")
    organization = store.create_entity(kind="organization", name="巡夜司")
    with pytest.raises(StoryStateError, match="faction profile"):
        store.get_faction_profile(organization["id"])
    with pytest.raises(StoryStateError, match="unsupported faction profile field"):
        store.update_faction_profile(
            faction["id"], {"structure": "大盟主统辖各堂"}, expected_revision_id=faction["revision_id"]
        )
    with pytest.raises(StoryStateError, match="unsupported faction profile field"):
        store.update_faction_profile(
            faction["id"], {"members": ["ent_person"], "allies": ["ent_faction"]},
            expected_revision_id=faction["revision_id"],
        )
    with pytest.raises(StoryStateError, match="at most 2000"):
        store.update_faction_profile(
            faction["id"], {"goals": "盟" * 2001}, expected_revision_id=faction["revision_id"]
        )


def test_faction_profile_uses_cas_and_removes_empty_row(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    faction = store.create_entity(kind="faction", name="逐日盟")
    saved = store.update_faction_profile(
        faction["id"], {"stance": "反对垄断"}, expected_revision_id=faction["revision_id"]
    )
    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_faction_profile(
            faction["id"], {"goals": "过期"}, expected_revision_id=faction["revision_id"]
        )
    store.update_faction_profile(faction["id"], {}, expected_revision_id=saved["revision_id"])
    with store._connect() as connection:
        assert connection.execute(
            "SELECT entity_id FROM story_faction_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall() == []
