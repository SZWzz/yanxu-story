import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_organization_profile_is_project_scoped_and_separate_from_summary(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    organization = alpha.create_entity(kind="organization", name="巡夜司", summary="王城的夜间治安机构")
    foreign = beta.create_entity(kind="organization", name="巡夜司")

    assert alpha.get_organization_profile(organization["id"]) == {
        "entity_id": organization["id"],
        "profile": {},
        "revision_id": organization["revision_id"],
    }
    saved = alpha.update_organization_profile(
        organization["id"],
        {"purpose": "守护王城", "structure": "司主统领三处", "operations": "夜间巡查"},
        expected_revision_id=organization["revision_id"],
    )

    assert saved["profile"] == {
        "purpose": "守护王城",
        "structure": "司主统领三处",
        "operations": "夜间巡查",
    }
    assert saved["revision_id"] != organization["revision_id"]
    assert alpha.get_entity(organization["id"])["summary"] == "王城的夜间治安机构"
    assert beta.get_organization_profile(foreign["id"])["profile"] == {}
    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_organization_profile(foreign["id"])


def test_organization_profile_rejects_wrong_kind_domain_ids_and_invalid_values(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    organization = store.create_entity(kind="organization", name="巡夜司")
    faction = store.create_entity(kind="faction", name="守夜人")

    with pytest.raises(StoryStateError, match="organization profile"):
        store.get_organization_profile(faction["id"])
    with pytest.raises(StoryStateError, match="unsupported organization profile field"):
        store.update_organization_profile(
            organization["id"],
            {"members": ["entity-person-1"], "headquarters_id": "entity-place-1"},
            expected_revision_id=organization["revision_id"],
        )
    with pytest.raises(StoryStateError, match="must be text"):
        store.update_organization_profile(
            organization["id"], {"structure": ["司主"]}, expected_revision_id=organization["revision_id"]
        )
    with pytest.raises(StoryStateError, match="at most 2000"):
        store.update_organization_profile(
            organization["id"], {"purpose": "守" * 2001}, expected_revision_id=organization["revision_id"]
        )


def test_organization_profile_uses_revision_cas_and_removes_empty_row(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    organization = store.create_entity(kind="organization", name="巡夜司")
    saved = store.update_organization_profile(
        organization["id"], {"purpose": "守护王城"}, expected_revision_id=organization["revision_id"]
    )

    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_organization_profile(
            organization["id"], {"structure": "过期草稿"}, expected_revision_id=organization["revision_id"]
        )

    cleared = store.update_organization_profile(
        organization["id"], {"purpose": "  "}, expected_revision_id=saved["revision_id"]
    )
    assert cleared["profile"] == {}
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT entity_id FROM story_organization_profiles WHERE project_id = ?", (store.project_id,)
        ).fetchall()
    assert rows == []


def test_organization_profile_schema_is_idempotent_and_entity_delete_cascades(tmp_path):
    first = StoryStateStore(tmp_path, project_id="alpha")
    organization = first.create_entity(kind="organization", name="巡夜司")
    first.update_organization_profile(
        organization["id"], {"operations": "夜巡"}, expected_revision_id=organization["revision_id"]
    )
    reopened = StoryStateStore(tmp_path, project_id="alpha")
    assert reopened.get_organization_profile(organization["id"])["profile"] == {"operations": "夜巡"}
    reopened.delete_entity(organization["id"], expected_revision_id=reopened.get_entity(organization["id"])["revision_id"])
    with reopened._connect() as connection:
        rows = connection.execute(
            "SELECT entity_id FROM story_organization_profiles WHERE project_id = ?", (reopened.project_id,)
        ).fetchall()
    assert rows == []
