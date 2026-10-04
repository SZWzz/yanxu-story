import pytest

from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore
from backend.story_term_profile_rules import normalize_term_profile


def test_term_profile_normalizes_aliases_without_changing_the_definition(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    term = store.create_entity(kind="term", name="灵气", summary="天地间可被修炼者吸收的能量")

    saved = store.update_term_profile(
        term["id"],
        {"aliases": [" 元气 ", "灵息", "元气", "", "LÍNG QÌ"], "domain": " 修炼 体系 ", "usage_note": "不要与灵力混用"},
        expected_revision_id=term["revision_id"],
    )

    assert saved["profile"] == {
        "aliases": ["元气", "灵息", "LÍNG QÌ"],
        "domain": "修炼 体系",
        "usage_note": "不要与灵力混用",
    }
    assert store.get_entity(term["id"])["summary"] == "天地间可被修炼者吸收的能量"


def test_term_profile_is_project_scoped_and_rejects_other_kinds_and_stale_revisions(tmp_path):
    alpha = StoryStateStore(tmp_path / "vault", project_id="alpha")
    beta = StoryStateStore(tmp_path / "vault", project_id="beta")
    term = alpha.create_entity(kind="term", name="灵气")
    foreign = beta.create_entity(kind="term", name="灵气")
    place = alpha.create_entity(kind="place", name="雾港")

    with pytest.raises(StoryStateError, match="entity not found"):
        alpha.get_term_profile(foreign["id"])
    with pytest.raises(StoryStateError, match="term profile"):
        alpha.get_term_profile(place["id"])
    saved = alpha.update_term_profile(
        term["id"], {"domain": "修炼"}, expected_revision_id=term["revision_id"]
    )
    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        alpha.update_term_profile(term["id"], {}, expected_revision_id=term["revision_id"])
    assert beta.get_term_profile(foreign["id"])["profile"] == {}
    alpha.update_term_profile(term["id"], {}, expected_revision_id=saved["revision_id"])
    with alpha._connect() as connection:
        assert connection.execute(
            "SELECT entity_id FROM story_term_profiles WHERE project_id = ?", (alpha.project_id,)
        ).fetchall() == []


def test_term_profile_validation_bounds_aliases_and_rejects_non_text_values():
    with pytest.raises(StoryStateError, match="at most 50"):
        normalize_term_profile({"aliases": [f"别名{i}" for i in range(51)]})
    with pytest.raises(StoryStateError, match="160 characters"):
        normalize_term_profile({"aliases": ["甲" * 161]})
    with pytest.raises(StoryStateError, match="usage_note must be text"):
        normalize_term_profile({"usage_note": 3})
    with pytest.raises(StoryStateError, match="unsupported term profile field"):
        normalize_term_profile({"first_seen": "第三章"})
