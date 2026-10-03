import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


def test_custom_relation_types_are_project_scoped_and_used_by_relationships(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    mentor_type = alpha.create_relation_type(
        label="互为盟约",
        aliases=["盟约关系"],
        direction="directed",
        source_kinds=["character"],
        target_kinds=["character"],
    )

    assert mentor_type["custom"] is True
    assert mentor_type["label"] == "互为盟约"
    assert mentor_type["id"].startswith("custom_")
    assert any(item["id"] == "friend" for item in alpha.list_relation_types())
    assert any(item["id"] == mentor_type["id"] for item in alpha.list_relation_types())
    assert all(item["id"] != mentor_type["id"] for item in beta.list_relation_types())

    teacher = alpha.create_entity(kind="character", name="Teacher")
    student = alpha.create_entity(kind="character", name="Student")
    relationship = alpha.create_relationship(
        source_entity_id=teacher["id"],
        target_entity_id=student["id"],
        relation_type="盟约关系",
    )

    assert relationship["relation_type"] == mentor_type["id"]
    assert alpha.list_relationships(relation_type="互为盟约")[0]["id"] == relationship["id"]


def test_custom_relation_type_enforces_endpoints_direction_cas_and_referenced_delete(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    type_row = store.create_relation_type(
        label="管理",
        direction="directed",
        source_kinds=["character"],
        target_kinds=["organization"],
    )
    person = store.create_entity(kind="character", name="Person")
    organization = store.create_entity(kind="organization", name="Guild")
    place = store.create_entity(kind="place", name="Town")

    with pytest.raises(StoryStateError, match="direction"):
        store.create_relationship(
            source_entity_id=person["id"],
            target_entity_id=organization["id"],
            relation_type=type_row["id"],
            direction="symmetric",
        )
    with pytest.raises(StoryStateError, match="incompatible endpoint kinds"):
        store.create_relationship(
            source_entity_id=place["id"],
            target_entity_id=organization["id"],
            relation_type=type_row["id"],
        )

    updated = store.update_relation_type(
        type_row["id"],
        expected_revision_id=type_row["revision_id"],
        label="统领",
    )
    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_relation_type(
            type_row["id"],
            expected_revision_id=type_row["revision_id"],
            label="指挥",
        )

    store.create_relationship(
        source_entity_id=person["id"],
        target_entity_id=organization["id"],
        relation_type=updated["id"],
    )
    with pytest.raises(StoryRevisionError, match="relation_type_in_use"):
        store.delete_relation_type(
            updated["id"], expected_revision_id=updated["revision_id"]
        )


def test_custom_relation_type_rejects_duplicate_label(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_relation_type(label="盟约", direction="symmetric")
    with pytest.raises(StoryStateError, match="already exists"):
        store.create_relation_type(label="盟约", direction="symmetric")


def test_custom_relation_type_can_be_deactivated_without_rewriting_existing_relationships(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    relation_type = store.create_relation_type(label="守约", direction="symmetric")
    person = store.create_entity(kind="character", name="甲")
    ally = store.create_entity(kind="character", name="乙")
    relationship = store.create_relationship(
        source_entity_id=person["id"],
        target_entity_id=ally["id"],
        relation_type=relation_type["id"],
    )

    inactive = store.update_relation_type(
        relation_type["id"],
        expected_revision_id=relation_type["revision_id"],
        active=False,
    )

    assert inactive["active"] is False
    with pytest.raises(StoryStateError, match="inactive"):
        store.create_relationship(
            source_entity_id=person["id"],
            target_entity_id=ally["id"],
            relation_type=relation_type["id"],
        )
