"""Character voices belong to the name-stable, project-scoped character profile."""

import json
import sqlite3
import zipfile
from contextlib import closing

import pytest

from backend import story_blueprint_repository as books
from backend.story_blueprint_rules import blueprint_content_hash, normalize_book_content
from backend.story_character_profile_sync import update_story_character_profile_record
from backend.story_knowledge import sync_story_record, sync_story_rule_documents
from backend.story_material_profile_schema import material_profile_schema, normalize_profile_patch
from backend.story_state import StoryRevisionError, StoryStateError, StoryStateStore


VOICE = {
    "speech_traits": "用问候代替道谢",
    "catchphrases": ["哟，吃了没？", "慢点呀！"],
    "taboo_phrases": ["谢谢"],
    "dialogue_example": "吃了没？给你留了饭。",
}


def test_voice_owned_by_character_profile_and_material_schema(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    person = store.create_entity(kind="character", name="小满")
    profile = {"gender": "女", **VOICE}
    saved = store.update_character_profile(person["id"], profile, expected_revision_id=person["revision_id"])
    assert saved["profile"] == profile
    assert saved["revision_id"] != person["revision_id"]
    assert StoryStateStore(tmp_path, project_id="alpha").get_character_profile(person["id"]) == saved
    with pytest.raises(StoryRevisionError, match="revision_conflict"):
        store.update_character_profile(person["id"], {}, expected_revision_id=person["revision_id"])
    assert books.get_head(store, "book") is None
    fields = {field["id"]: field for field in material_profile_schema("character")["fields"]}
    patch = {f"builtin:{field}": value for field, value in VOICE.items()}
    for key, value in patch.items():
        assert fields[key]["value_type"] == ("string_list" if isinstance(value, list) else "text")
    assert normalize_profile_patch("character", patch) == patch
    with pytest.raises(StoryStateError):
        normalize_profile_patch("place", patch)


@pytest.mark.parametrize(("bad", "match"), [
    ({"speech_traits": "字" * 201}, "200"),
    ({"catchphrases": ["长" * 81]}, "80"),
    ({"taboo_phrases": ["词"] * 7}, "6"),
    ({"dialogue_example": "字" * 301}, "300"),
    ({"catchphrases": "哟"}, "list"),
    ({"taboo_phrases": [1]}, "text"),
    ({"catchphrases": [" 同一句 "], "taboo_phrases": ["同一句"]}, "口头禅"),
])
def test_invalid_voice_does_not_change_character(tmp_path, bad, match):
    store = StoryStateStore(tmp_path)
    person = store.create_entity(kind="character", name="小满")
    with pytest.raises(StoryStateError, match=match):
        store.update_character_profile(person["id"], bad, expected_revision_id=person["revision_id"])
    assert store.get_character_profile(person["id"])["profile"] == {}
    assert store.get_entity(person["id"])["revision_id"] == person["revision_id"]


def _old_book(store, revision, cards):
    book = normalize_book_content({"character_voice_cards": cards})
    books.insert_revision(
        store, revision_id=revision, scope_key="book", content=book,
        content_hash=blueprint_content_hash(book), parent_revision_id=None, draft_id=None, source={},
    )
    books.upsert_head(store, scope_key="book", chapter_id=None, current_revision_id=revision)


def _downgrade_profile_schema(store):
    # Retain all original profile fields and every historical book, as in an old vault.
    with store._connect() as db:
        db.execute("UPDATE schema_meta SET value = '15' WHERE key = 'schema_version'")
        columns = {row[1] for row in db.execute("PRAGMA table_info(story_entity_profiles)")}
        for field in VOICE:
            if field in columns:
                db.execute(f"ALTER TABLE story_entity_profiles DROP COLUMN {field}")


def test_old_book_voice_migration_is_atomic_scoped_and_only_runs_once(tmp_path):
    alpha = StoryStateStore(tmp_path, project_id="alpha")
    beta = StoryStateStore(tmp_path, project_id="beta")
    one = alpha.create_entity(kind="character", name="小满")
    other = alpha.create_entity(kind="character", name="旧版独有")
    place = alpha.create_entity(kind="place", name="食堂")
    two = beta.create_entity(kind="character", name="小满")
    existing = alpha.update_character_profile(
        one["id"], {"personality": "温和"}, expected_revision_id=one["revision_id"]
    )
    _old_book(alpha, "v1", [{"entity_id": other["id"], "speech_traits": "旧版本"}])
    legacy = {field: value for field, value in VOICE.items() if field != "dialogue_example"}
    legacy["speech_traits"] = "爱停顿  两秒。\n接着反问。"
    _old_book(alpha, "v2", [
        {"entity_id": one["id"], **legacy},
        {"entity_id": place["id"], "speech_traits": "地点"},
        {"entity_id": two["id"], "speech_traits": "串项目"},
        {"entity_id": "missing", "speech_traits": "已不存在"},
    ])
    _old_book(beta, "v2", [{"entity_id": two["id"], "speech_traits": "直白"}])
    revision = books.get_revision(alpha, "v2")
    _downgrade_profile_schema(alpha)
    reopened = StoryStateStore(tmp_path, project_id="alpha")
    imported = reopened.get_character_profile(one["id"])
    assert imported["profile"] == {"personality": "温和", **legacy}
    assert imported["revision_id"] != existing["revision_id"]
    assert reopened.get_character_profile(other["id"])["profile"] == {}
    assert beta.get_character_profile(two["id"])["profile"] == {"speech_traits": "直白"}
    with reopened._connect() as db:
        assert db.execute("SELECT count(*) FROM story_entity_profiles").fetchone()[0] == 2
    assert books.get_revision(reopened, "v2") == revision
    cleared = reopened.update_character_profile(
        one["id"], {"personality": "温和"}, expected_revision_id=imported["revision_id"]
    )
    assert StoryStateStore(tmp_path, project_id="alpha").get_character_profile(one["id"]) == cleared


def test_unverified_book_is_never_migrated_to_canon(tmp_path):
    store = StoryStateStore(tmp_path)
    person = store.create_entity(kind="character", name="小满")
    _old_book(store, "v1", [{"entity_id": person["id"], "speech_traits": "坦率"}])
    _downgrade_profile_schema(store)
    with store._connect() as db:
        db.execute("UPDATE story_blueprint_revisions SET content_hash = 'damaged' WHERE id = 'v1'")
    fresh = StoryStateStore(tmp_path)
    assert fresh.get_character_profile(person["id"])["profile"] == {}
    assert fresh.get_entity(person["id"])["revision_id"] == person["revision_id"]
    assert books.get_revision(fresh, "v1")["content_hash"] == "damaged"


def test_restore_v15_archive_preserves_existing_profiles_and_adds_missing_rows(tmp_path, monkeypatch):
    from backend.story_backup import create_story_backup, restore_story_backup

    vault = tmp_path / "original"
    store = StoryStateStore(vault)
    store.get_project()
    person = store.create_entity(kind="character", name="小满")
    second = store.create_entity(kind="character", name="谷雨")
    store.update_character_profile(
        second["id"], {"personality": "活泼"}, expected_revision_id=second["revision_id"]
    )
    _old_book(store, "v1", [
        {"entity_id": person["id"], "speech_traits": "坦率"},
        {"entity_id": second["id"], "catchphrases": ["走啊！"]},
    ])
    _downgrade_profile_schema(store)
    with monkeypatch.context() as old_version:
        old_version.setattr("backend.story_backup.SCHEMA_VERSION", 15)
        archive = create_story_backup(store, vault, tmp_path / "old.zip")
    with zipfile.ZipFile(archive) as old:
        manifest = json.loads(old.read("manifest.json"))
        assert manifest["schema_version"] == 15
        assert manifest["counts"]["story_entity_profiles"] == 1
        with closing(sqlite3.connect(old.extract("story.sqlite3", tmp_path / "archive-check"))) as archived:
            assert archived.execute("SELECT value FROM schema_meta WHERE key = 'schema_version'").fetchone()[0] == "15"
            assert not set(VOICE).intersection(row[1] for row in archived.execute("PRAGMA table_info(story_entity_profiles)"))
    restored = tmp_path / "restored"
    result = restore_story_backup(archive, restored, project_id="default")
    assert result["counts"]["story_entity_profiles"] == 2
    current = StoryStateStore(restored)
    assert current.schema_info()["schema_version"] == 16
    assert current.get_character_profile(person["id"])["profile"] == {"speech_traits": "坦率"}
    assert current.get_character_profile(second["id"])["profile"] == {"personality": "活泼", "catchphrases": ["走啊！"]}


def test_interrupted_upgrade_rolls_back_columns_and_allows_a_clean_retry(tmp_path):
    store = StoryStateStore(tmp_path)
    person = store.create_entity(kind="character", name="小满")
    _old_book(store, "v1", [{"entity_id": person["id"], "speech_traits": "坦率"}])
    _downgrade_profile_schema(store)
    with store._connect() as db:
        db.execute(
            """CREATE TRIGGER interrupted BEFORE UPDATE OF revision_id ON entities
               BEGIN SELECT RAISE(ABORT, 'interrupted'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        StoryStateStore(tmp_path)
    with store._connect() as db:
        assert not set(VOICE).intersection(row[1] for row in db.execute("PRAGMA table_info(story_entity_profiles)"))
        assert db.execute("SELECT COUNT(*) FROM story_entity_profiles").fetchone()[0] == 0
        db.execute("DROP TRIGGER interrupted")
    fresh = StoryStateStore(tmp_path)
    assert fresh.get_character_profile(person["id"])["profile"] == {"speech_traits": "坦率"}


def test_legacy_conflicting_phrases_never_block_unrelated_profile_edits(tmp_path):
    store = StoryStateStore(tmp_path)
    person = store.create_entity(kind="character", name="小满")
    conflicting = {"catchphrases": ["吃了没？"], "taboo_phrases": ["吃了没？"]}
    _old_book(store, "v1", [{"entity_id": person["id"], **conflicting}])
    _downgrade_profile_schema(store)
    fresh = StoryStateStore(tmp_path)
    migrated = fresh.get_character_profile(person["id"])
    assert migrated["profile"] == conflicting
    saved = fresh.update_character_profile(
        person["id"], {**conflicting, "goals": "回家"}, expected_revision_id=migrated["revision_id"]
    )
    assert saved["profile"] == {**conflicting, "goals": "回家"}


def test_character_voice_markdown_round_trip_and_old_character_block(tmp_path):
    store = StoryStateStore(tmp_path / "vault")
    notes = tmp_path / "notes"
    notes.mkdir()
    person = store.create_entity(kind="character", name="小满")
    store.update_character_profile(person["id"], {"gender": "女"}, expected_revision_id=person["revision_id"])
    sync_story_record(notes, store, "entity", store.get_entity(person["id"]))
    path = notes / "人物.md"
    before = path.read_text(encoding="utf-8")
    profile = {"gender": "女", **VOICE, "speech_traits": "爱停顿  两秒。\n接着反问。"}
    update_story_character_profile_record(
        notes, store, person["id"], profile, expected_revision_id=store.get_entity(person["id"])["revision_id"]
    )
    current = path.read_text(encoding="utf-8")
    for label in ("说话习惯", "口头禅", "禁用表达", "典型对白"):
        assert f"- {label}：" in current
    path.write_text(current.replace("吃了没？给你留了饭。", "吃了没？"), encoding="utf-8")
    assert not sync_story_rule_documents(notes, store)["errors"]
    expected = {**profile, "dialogue_example": "吃了没？"}
    assert store.get_character_profile(person["id"])["profile"] == expected
    # A pre-migration Markdown block must not drop the imported voice fields on first sync.
    path.write_text(before.replace("性别：女", "性别：未知"), encoding="utf-8")
    assert not sync_story_rule_documents(notes, store)["errors"]
    assert store.get_character_profile(person["id"])["profile"] == {**expected, "gender": "未知"}
