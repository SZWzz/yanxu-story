"""Scoped book proposals use the adopted edition and keep character voices separate."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest

from backend import story_blueprint_repository as repo
from backend.story_blueprint_rules import BlueprintValidationError, normalize_book_content
from backend.story_blueprint_service import BlueprintConflict
from backend.story_canonical import canonical_size
from backend.story_state import StoryStateStore


def test_book_selection_cannot_change_character_profiles():
    from backend.story_blueprint_settings import merge_book_settings

    with pytest.raises(BlueprintValidationError):
        merge_book_settings(normalize_book_content({}), {
            "character_voice_cards": [{"entity_id": "a", "speech_traits": "慢"}],
        }, sections=("voices",), character_ids=("a",))


@pytest.fixture
def service(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="钟楼")
    return store.blueprint_service()


def _request(service, patch, *, sections=("themes",), ids=(), mode="selected", op="offer"):
    current = service.current("book")
    binding = {
        "version": 1, "mode": mode, "sections": list(sections), "character_ids": list(ids),
        "instance": service.store.get_project(create_if_missing=False)["onboarding_instance"],
        "base_revision_id": current["adopted_revision_id"], "base_content_hash": current["content_hash"],
        "characters": {},
    }
    return {
        "target_snapshot": current["target_ref"], "book_settings": binding, "content": patch,
        "source": {"kind": "agent_tool_call", "id": "call", "hash": "args", "session_id": "s", "turn_id": "t"},
        "operation_id": op,
    }


def _manual(service, content, op="manual"):
    book = service.current("book")
    return service.save_draft(
        scope_key="book", content=content, base_content_hash=book["content_hash"],
        base_adopted_revision_id=book["adopted_revision_id"], base_book_revision_id=book["adopted_revision_id"],
        operation_id=op,
    )["draft_id"]


def _adopt(service, draft_id):
    book = service.current("book")
    return service.adopt(
        draft_id=draft_id, expected_draft_revision=1, expected_current_hash=book["content_hash"],
        expected_adopted_revision_id=book["adopted_revision_id"], operation_id="adopt-" + draft_id,
    )


def test_compose_keeps_existing_values_and_drafts_and_replays_after_adoption(service):
    _adopt(service, _manual(service, {
        "premise": "前提", "structure": "原稿", "author_notes": "保密",
        "style_profile": {"voice_exemplars": ["私有样稿"]},
        "reference_isolation": {"source_analysis_path": "分析.md"},
    }))
    before = service.current("book")
    manual = _manual(service, {"premise": "本地内容"}, "other-manual")
    other = service.stage_proposal(target_snapshot=before["target_ref"], content={"premise": "旧待审"},
                                   source={}, operation_id="other")["proposal"]["id"]
    sections = ("premise", "synopsis", "themes", "structure", "style")
    request = _request(service, {"themes": "选择"}, mode="compose", sections=sections)
    receipt = service.stage_proposal(**request)
    proposal = receipt["proposal"]
    assert "私有样稿" not in str(receipt)
    assert proposal["source"]["book_settings"]["sections"] == ["themes"]
    assert "unavailable_voice_count" not in proposal["source"]["book_settings"]
    assert service.draft(proposal["id"])["content"] == {**before["content"], "themes": "选择"}
    assert service.current("book") == before
    assert service.draft(manual)["content"]["premise"] == "本地内容"
    assert service.draft(other)["content"]["premise"] == "旧待审"
    assert service.pending_proposals()["count"] == 2
    assert service.stage_proposal(**request) == receipt
    _adopt(service, proposal["id"])
    assert service.current("book")["content"] == {**before["content"], "themes": "选择"}
    assert service.stage_proposal(**request) == receipt
    assert service.draft(other)["freshness"]["state"] == "stale"
    assert service.draft(manual)["freshness"]["state"] == "stale"


def test_selected_merges_per_field_preserving_samples_references():
    from backend.story_blueprint_settings import merge_book_settings

    old = normalize_book_content({
        "references": [{"kind": "entity", "id": "a"}], "chapter_notes": [{"chapter_id": "ch", "note": "旧"}],
        "thread_plans": [{"thread_id": "t", "note": "旧"}], "author_notes": "留白",
        "style_profile": {
            "sentence_rhythm": "balanced", "custom_banned_phrases": ["竟然"], "voice_exemplars": ["样稿"],
            "contrast_pairs": [{"ai_pattern": "旧", "preferred": "新"}],
        },
        "reference_isolation": {
            "source_analysis_path": "原路径", "forbidden_proper_nouns": ["海岸", "塔"],
            "local_replacement_hints": {"海岸": "山", "塔": "钟"},
        },
    })
    patch = {
        "author_notes": "别揭晓", "style_requirements": "克制",
        "style_profile": {"pov_distance": "first_person", "custom_banned_phrases": ["竟然", " 突然 ", "突然"]},
        "reference_isolation": {
            "template_name": "钟楼", "forbidden_proper_nouns": ["塔", "云", "云"],
            "local_replacement_hints": {"海岸": "水岸", "云": "雾"},
        },
    }
    original = deepcopy((old, patch))
    result = merge_book_settings(old, patch, sections=("notes", "style", "reference"),
                                 character_ids=())
    assert (old, patch) == original
    assert result == {
        **old, "author_notes": "别揭晓", "style_requirements": "克制",
        "style_profile": {**old["style_profile"], "pov_distance": "first_person",
                          "custom_banned_phrases": ["竟然", "突然"]},
        "reference_isolation": {**old["reference_isolation"], "template_name": "钟楼",
                                "forbidden_proper_nouns": ["海岸", "塔", "云"],
                                "local_replacement_hints": {"海岸": "水岸", "塔": "钟", "云": "雾"}},
    }


@pytest.mark.parametrize("patch", [
    {}, {"themes": "不变"}, {"themes": " "}, {"themes": None}, {"themes": False},
    {"source": {}}, {"operation_id": "faked"}, {"adopted_revision_id": "faked"}, {"sections": ["notes"]},
    {"style_profile": {}}, {"style_profile": {"anti_ai_strictness": 0}},
    {"style_profile": {"custom_banned_phrases": [""]}}, {"style_profile": {"dialogue_ratio_hint": 1}},
    {"style_profile": {"voice_exemplars": ["新稿"]}}, {"style_profile": {"contrast_pairs": []}},
    {"reference_isolation": {"source_analysis_path": "伪造"}}, {"reference_isolation": {"template_name": " "}},
    {"reference_isolation": {"local_replacement_hints": {"原词": 1}}},
    {"reference_isolation": {"forbidden_proper_nouns": [None]}}, {"references": []},
    {"character_voice_cards": []}, {"character_voice_cards": [{"entity_id": "a"}]},
    {"character_voice_cards": [{"entity_id": "x", "speech_traits": "越界"}]},
    {"character_voice_cards": [{"entity_id": "a", "speech_traits": "重复"}] * 2},
    {"character_voice_cards": [{"entity_id": "a", "speech_traits": "   "}]},
    {"character_voice_cards": [{"entity_id": "a", "speech_traits": "长" * 201}]},
    {"character_voice_cards": [{"entity_id": "a", "catchphrase": "错名"}]},
    {"character_voice_cards": [{"entity_id": "a", "catchphrases": ["长" * 81]}]},
    {"character_voice_cards": [{"entity_id": "a", "catchphrases": list("一二三四五六")}]},
    {"character_voice_cards": [{"entity_id": "a", "taboo_phrases": [" 早 "]}]},
    {"character_voice_cards": [{"entity_id": "a", "taboo_phrases": [True]}]},
])
def test_raw_invalid_or_empty_change_is_rejected(patch):
    from backend.story_blueprint_settings import merge_book_settings

    old = normalize_book_content({"themes": "不变"})
    with pytest.raises(BlueprintValidationError):
        merge_book_settings(old, patch, sections=("themes", "style", "reference"), character_ids=())


def _hide(store, entity_id):
    with store._connect() as db:
        db.execute(
            "INSERT INTO story_material_bindings(project_id,entity_id,type_id,created_at) VALUES(?,?,?,?)",
            (store.project_id, entity_id, "custom", "now"),
        )


@pytest.mark.parametrize("manual", [True, False])
def test_book_writes_redirect_voice_edits_to_character_profile(service, manual):
    content = {"character_voice_cards": [{"entity_id": "a", "speech_traits": "慢"}]}
    with pytest.raises(BlueprintValidationError, match="人物资料"):
        if manual:
            _manual(service, content)
        else:
            service.stage_proposal(target_snapshot=service.current("book")["target_ref"],
                                   content=content, source={}, operation_id="stage")
    assert not service.drafts("book")["items"]


def test_old_edition_is_verified_and_kept_in_history_but_never_reinstates_voice(service):
    from backend.story_blueprint_rules import blueprint_content_hash

    legacy = normalize_book_content({"themes": "旧主题", "character_voice_cards": [
        {"entity_id": "lost", "speech_traits": "旧口头禅"}]})
    with service.store.transaction(immediate=True):
        repo.insert_revision(service.store, revision_id="old", scope_key="book", content=legacy,
                             content_hash=blueprint_content_hash(legacy), parent_revision_id=None,
                             draft_id=None, source={})
        repo.upsert_head(service.store, scope_key="book", chapter_id=None, current_revision_id="old")
    current = service.current("book")
    assert current["alignment"] == "adopted"
    assert "character_voice_cards" not in current["content"]
    assert "旧口头禅" in str(service.revision("old"))
    _adopt(service, service.stage_proposal(**_request(service, {"themes": "新主题"}))["proposal"]["id"])
    current = service.current("book")
    restored = service.restore(revision_id="old", expected_current_hash=current["content_hash"],
                               expected_adopted_revision_id=current["adopted_revision_id"], operation_id="restore")
    assert "character_voice_cards" not in service.revision(restored["revision_id"])["content"]
    assert service.current("book")["content"]["themes"] == "旧主题"
    assert "旧口头禅" in str(service.revision("old"))


def test_voice_overview_filters_before_paging_and_keeps_projects_separate(service, tmp_path):
    store = service.store
    other = StoryStateStore(tmp_path, project_id="beta")
    other.create_project(project_id="beta", name="另一本书")
    for db, name in ((store, "A"), (store, "B"), (store, "C"), (other, "D"), (store, "E")):
        row = db.create_entity(kind="character", name=name, status="archived" if name == "E" else "active")
        db.update_character_profile(row["id"], {"speech_traits": name, "background": "隐私"},
                                    expected_revision_id=row["revision_id"])
        if name == "A":
            _hide(db, row["id"])
    page = service.character_voices(query="", offset=1, limit=1)
    assert page["project_id"] == "alpha" and page["total"] == 2
    assert page["items"][0]["name"] == "C" and "隐私" not in str(page)
    assert service.character_voices(query="b", offset=0, limit=1)["total"] == 1


def test_replay_binds_patch_before_normalization_source_and_selection(service):
    request = _request(service, {"style_profile": {"custom_banned_phrases": ["突然"]}}, sections=("style",))
    original = service.stage_proposal(**request)
    for change in (
        {"content": {"style_profile": {"custom_banned_phrases": ["突然", "突然"]}}},
        {"source": {**request["source"], "id": "different-call"}},
        {"source": {**request["source"], "session_id": "different-session"}},
        {"book_settings": {**request["book_settings"], "sections": ["themes", "style"]}},
        {"target_snapshot": {**request["target_snapshot"], "book_revision_id": "bad"}},
    ):
        with pytest.raises(BlueprintConflict) as caught:
            service.stage_proposal(**{**request, **change})
        assert caught.value.code == "operation_conflict"
    assert service.stage_proposal(**request) == original
    assert service.pending_proposals()["count"] == 1


def test_invalid_binding_or_target_cannot_fall_back_to_replacement(service):
    request = _request(service, {"themes": "选择"})
    for change in (
        {"version": True}, {"version": 2}, {"unexpected": True}, {"mode": "other"}, {"mode": "compose"},
        {"sections": ["bogus"]}, {"sections": ["themes", "themes"]}, {"sections": ["themes", "premise"]},
        {"character_ids": ["a"]}, {"sections": ["themes", "voices"]}, {"characters": {"a": "bogus"}},
        {"instance": "old"}, {"base_content_hash": "wrong"}, {"base_revision_id": "old"},
    ):
        with pytest.raises((BlueprintValidationError, BlueprintConflict)):
            service.stage_proposal(**{**request, "book_settings": {**request["book_settings"], **change}})
    for key in ("current_content_hash", "adopted_revision_id", "book_revision_id"):
        for change in (None, "old"):
            target = dict(request["target_snapshot"])
            if change:
                target[key] = change
            else:
                target.pop(key)
            with pytest.raises((BlueprintValidationError, BlueprintConflict)):
                service.stage_proposal(**{**request, "target_snapshot": target})
    with pytest.raises(BlueprintValidationError):
        service.stage_proposal(**request, outline_only=True)
    assert service.pending_proposals()["count"] == 0
    assert service.operation("offer")["status"] == "absent"


def test_frozen_target_rejects_even_a_newly_read_edition_with_identical_content(service):
    _adopt(service, _manual(service, {"premise": "相同"}))
    request = _request(service, {"themes": "选择"})
    _adopt(service, _manual(service, {"premise": "相同"}, "again"))
    request["target_snapshot"] = service.current("book")["target_ref"]
    with pytest.raises(BlueprintConflict):
        service.stage_proposal(**request)
    assert service.pending_proposals()["count"] == 0


def test_instance_change_blocks_old_request_replay_and_adoption(service):
    request = _request(service, {"themes": "选择"})
    draft_id = service.stage_proposal(**request)["proposal"]["id"]
    with service.store._connect() as db:
        db.execute("UPDATE projects SET onboarding_instance='recreated' WHERE id='alpha'")
    with pytest.raises(BlueprintConflict):
        service.stage_proposal(**request)
    with pytest.raises(BlueprintConflict):
        _adopt(service, draft_id)
    assert service.current("book")["alignment"] == "empty"


def test_full_candidate_budget_counts_preserved_text_and_utf8(service):
    from backend.story_blueprint_settings import preview_book_settings

    _adopt(service, _manual(service, {"author_notes": "钟" * 9_800}))
    book = service.current("book")
    limit = 30_000 - canonical_size(book["content"])
    request = _request(service, {"themes": "a" * (limit + 1)})
    with pytest.raises(BlueprintValidationError) as caught:
        preview_book_settings(service.store, book, request["content"], request["book_settings"])
    assert caught.value.code == "proposal_too_large"
    with pytest.raises(BlueprintValidationError) as caught:
        service.stage_proposal(**request)
    assert caught.value.code == "proposal_too_large"
    assert service.operation("offer")["status"] == "absent"
    assert service.pending_proposals()["count"] == 0
    request["content"] = {"themes": "a" * limit}
    draft = service.draft(service.stage_proposal(**request)["proposal"]["id"])
    assert canonical_size(draft["content"]) == 30_000
    assert draft["content"]["author_notes"] == book["content"]["author_notes"]


def test_two_windows_compete_for_one_turn_receipt(service, tmp_path):
    second = StoryStateStore(tmp_path, project_id="alpha").blueprint_service()
    start = Barrier(2)

    def compete(window, text):
        request = _request(window, {"themes": text})
        request["source"]["id"] = "call-" + text
        start.wait(timeout=15)
        try:
            return window.stage_proposal(**request)
        except BlueprintConflict as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(compete, window, text) for window, text in ((service, "选择"), (second, "预知"))]
        outcomes = [call.result() for call in calls]
    assert outcomes.count("operation_conflict") == 1
    assert service.operation("offer")["receipt"] in outcomes
    assert service.pending_proposals()["count"] == 1
    assert service.current("book")["alignment"] == "empty"


def test_compose_cannot_replace_private_fields_or_drop_a_chosen_style(service):
    _adopt(service, _manual(service, {
        "author_notes": "保留", "style_profile": {"pov_distance": "close_third", "sentence_rhythm": "action_short"},
    }))
    for forbidden in (
        {"author_notes": "覆盖"}, {"style_profile": {"voice_exemplars": ["覆盖"]}},
        {"reference_isolation": {"template_name": "覆盖"}}, {"character_voice_cards": []},
        {"style_profile": {"pov_distance": "unspecified"}}, {"style_profile": {"sentence_rhythm": "unspecified"}},
    ):
        request = _request(service, {"themes": "新主题", **forbidden}, mode="compose",
                           sections=("premise", "synopsis", "themes", "structure", "style"))
        with pytest.raises(BlueprintValidationError):
            service.stage_proposal(**request)
    assert service.pending_proposals()["count"] == 0


def test_implicit_project_with_an_instance_can_stage_explicit_request(tmp_path):
    store = StoryStateStore(tmp_path)
    project = store.get_project()
    assert project["is_implicit"] and project["onboarding_instance"]
    service = store.blueprint_service()
    receipt = service.stage_proposal(**_request(service, {"themes": "选择"}))
    assert receipt["proposal"]["status"] == "proposed"


def test_review_and_adoption_block_a_modified_candidate(service):
    request = _request(service, {"themes": "选择"})
    draft_id = service.stage_proposal(**request)["proposal"]["id"]
    with service.store._connect() as db:
        db.execute(
            "UPDATE story_blueprint_drafts SET content_json=? WHERE project_id=? AND id=?",
            ('{"author_notes":"越界"}', service.store.project_id, draft_id),
        )
    assert service.pending_proposals()["items"][0]["freshness"]["state"] != "fresh"
    with pytest.raises(BlueprintConflict):
        _adopt(service, draft_id)
    assert service.current("book")["alignment"] == "empty"


def test_bad_raw_patch_cannot_escape_as_an_internal_error(service):
    with pytest.raises(BlueprintValidationError):
        service.stage_proposal(**_request(service, {"themes": float("nan")}))
    assert service.operation("offer")["status"] == "absent"


@pytest.mark.parametrize("changed", [True, False])
def test_legacy_pending_book_drafts_are_readable_and_cannot_reinstate_voice(service, changed):
    from backend.story_blueprint_rules import blueprint_content_hash

    original = normalize_book_content({"character_voice_cards": [{"entity_id": "a", "speech_traits": "轻声"}]})
    prior = blueprint_content_hash(original)
    draft = {**original, "themes": "时代"}
    if changed:
        draft["character_voice_cards"] = [{"entity_id": "a", "speech_traits": "慢"}]
    with service.store.transaction(immediate=True):
        repo.insert_revision(service.store, revision_id="old", scope_key="book", content=original, content_hash=prior,
                             parent_revision_id=None, draft_id=None, source={})
        repo.upsert_head(service.store, scope_key="book", chapter_id=None, current_revision_id="old")
        repo.insert_draft(service.store, draft_id="pending", scope_key="book", revision=1, origin="ai",
                          status="proposed", content=draft, content_hash=blueprint_content_hash(draft),
                          base_content_hash=prior, base_adopted_revision_id="old", base_book_revision_id="old")
    assert service.draft("pending")["content"] == draft
    if changed:
        assert "人物资料" in service.pending_proposals()["items"][0]["freshness"]["reason"]
        with pytest.raises(BlueprintConflict, match="人物资料"):
            _adopt(service, "pending")
    else:
        receipt = _adopt(service, "pending")
        current = service.current("book")
        assert current["content"]["themes"] == "时代"
        assert receipt["content_hash"] == blueprint_content_hash(current["content"])
        assert "character_voice_cards" not in service.revision(receipt["revision_id"])["content"]
