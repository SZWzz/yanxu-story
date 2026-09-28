from pathlib import Path

import pytest

from tests.synthetic_novel import (
    LONG_CHAPTER_INDEX,
    MAIN_PROJECT_ID,
    RIVAL_PROJECT_ID,
    build_k10,
)


@pytest.fixture(scope="module")
def novel(tmp_path_factory):
    return build_k10(Path(tmp_path_factory.mktemp("k10-acceptance")))


def test_k10_fixture_has_isolated_same_name_projects_and_the_required_story_scale(novel):
    assert novel.main.project_id == MAIN_PROJECT_ID
    assert novel.rival.project_id == RIVAL_PROJECT_ID
    main_twin = novel.entity_by_name("示例人物")
    rival_twin = next(iter(novel.rival_entities.values()))
    assert main_twin["name"] == rival_twin["name"]
    assert main_twin["id"] != rival_twin["id"]
    assert len(novel.chapters) == 60
    assert len(novel.read_note(novel.chapter(LONG_CHAPTER_INDEX))) > 30_000
    assert len(novel.entities) + len(novel.facts) + len(novel.relationships) + len(novel.threads) >= 500


def test_k10_fixture_models_alliance_break_and_renewal_as_one_temporal_relationship(novel):
    timeline = novel.observations["alliance_timeline"]
    assert timeline["statuses"] == ["active", "ended", "active"]
    for position_id, expected in zip(timeline["position_ids"], timeline["statuses"], strict=True):
        phase = novel.main.relationship_episode_at(
            timeline["relationship_id"], at_position_id=position_id
        )
        assert phase["status"] == expected
    assert len(novel.main.list_relationship_episodes(timeline["relationship_id"])) == 4
