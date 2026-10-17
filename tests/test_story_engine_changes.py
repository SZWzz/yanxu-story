import json

import pytest

import backend.story_engine_changes as story_engine_changes
from backend.story_engine_changes import StoryEngineChangeService
from backend.story_engine_queries import StoryQueryScope
from backend.story_material_field_service import MaterialFieldService
from backend.story_state import StoryStateStore


def _store(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    return store


def _action(action_id, action_type, **values):
    return {"action_id": action_id, "type": action_type, **values}


def _request(*actions, version="story-engine.v1"):
    return {"schema_version": version, "actions": list(actions)}


def test_simulation_is_pure_and_returns_a_normalized_preview(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    service = StoryEngineChangeService(store, notes_root=notes_root)
    request = _request(
        _action(
            "edit-person",
            "set_material_fields",
            entity_id=person["id"],
            core={"summary": "  渡口受伤  "},
            profile={"builtin:appearance": "  衣袖染血  "},
        )
    )

    before_entity = store.get_entity(person["id"])
    with store._connect() as connection:
        before = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("proposals", "story_events", "story_cognitions", "story_disclosures", "story_commits")
        }
    before_files = sorted(path.relative_to(notes_root).as_posix() for path in notes_root.rglob("*"))

    preview = service.simulate(
        request, scope=StoryQueryScope(project_id="alpha")
    )

    assert preview["status"] == "valid"
    assert preview["actions"][0]["before"]["core"]["summary"] == "旧摘要"
    assert preview["actions"][0]["after"]["core"]["summary"] == "渡口受伤"
    assert preview["actions"][0]["after"]["profile"]["builtin:appearance"] == "衣袖染血"
    assert store.get_entity(person["id"])["revision_id"] == before_entity["revision_id"]
    with store._connect() as connection:
        after = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in before
        }
    assert after == before
    assert sorted(path.relative_to(notes_root).as_posix() for path in notes_root.rglob("*")) == before_files


def test_all_registered_action_kinds_simulate_against_existing_records(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    knower = store.create_entity(kind="character", name="乙")
    first = store.create_position(label="渡口前", ordinal=1)
    second = store.create_position(label="渡口", ordinal=2)
    relationship = store.create_relationship(
        source_entity_id=person["id"], target_entity_id=knower["id"], relation_type="friend"
    )
    event = store.create_event(title="灯标熄灭", position_id=second["id"])
    thread = store.create_thread(title="渡口线索")
    request = _request(
        _action("fields", "set_material_fields", entity_id=person["id"], core={"summary": "受伤"}),
        _action("event", "record_event", title="失去灯标", position_id=second["id"], occurrence="occurred"),
        _action(
            "episode", "record_relationship_episode", relationship_id=relationship["id"],
            status="ended", start_position_id=second["id"],
        ),
        _action(
            "belief", "record_cognition", knower_entity_id=knower["id"], record_type="event",
            record_id=event["id"], stance="believes", content="甲只是摔伤", from_position_id=second["id"],
        ),
        _action(
            "reader", "record_disclosure", record_type="entity", record_id=person["id"],
            audience="reader", position_id=second["id"],
        ),
        _action(
            "storyline", "link_storyline_event", thread_id=thread["id"], event_id=event["id"],
            stage="progress", position_id=second["id"],
        ),
    )

    result = StoryEngineChangeService(store).simulate(request)

    assert result["status"] == "valid"
    assert [item["type"] for item in result["actions"]] == [
        "set_material_fields", "record_event", "record_relationship_episode",
        "record_cognition", "record_disclosure", "link_storyline_event",
    ]
    assert len(result["actions"]) == 6
    assert len(result["read_set"]["records"]) >= 6


def test_event_participants_are_existing_scoped_entities_in_the_read_set(tmp_path):
    store = _store(tmp_path)
    participant = store.create_entity(kind="character", name="同行者")
    position = store.create_position(label="渡口", ordinal=1)
    service = StoryEngineChangeService(store)
    request = _request(
        _action(
            "event",
            "record_event",
            title="渡口会合",
            position_id=position["id"],
            participant_entity_ids=[participant["id"]],
        )
    )

    preview = service.simulate(request)

    assert preview["status"] == "valid"
    assert preview["actions"][0]["after"]["participant_entity_ids"] == [participant["id"]]
    assert {row["id"] for row in preview["read_set"]["records"] if row["type"] == "entity"} == {
        participant["id"]
    }


def test_event_participant_from_another_project_is_rejected(tmp_path):
    store = _store(tmp_path)
    foreign_store = StoryStateStore(tmp_path / "vault", project_id="beta")
    foreign_store.create_project(project_id="beta", name="beta")
    foreign_participant = foreign_store.create_entity(kind="character", name="外部人物")
    position = store.create_position(label="渡口", ordinal=1)
    request = _request(
        _action(
            "event",
            "record_event",
            title="渡口会合",
            position_id=position["id"],
            participant_entity_ids=[foreign_participant["id"]],
        )
    )

    with pytest.raises(ValueError) as exc:
        StoryEngineChangeService(store).simulate(request)

    assert getattr(exc.value, "code", None) == "reference_not_found"
    assert foreign_participant["id"] not in str(exc.value)


def test_reader_disclosure_action_cannot_claim_a_character_as_reader(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    knower = store.create_entity(kind="character", name="乙")
    position = store.create_position(label="渡口", ordinal=1)
    service = StoryEngineChangeService(store)
    request = _request(
        _action(
            "disclosure",
            "record_disclosure",
            record_type="fact",
            record_id=store.create_fact(subject_entity_id=person["id"], predicate="受伤", object_value="是")["id"],
            audience=knower["id"],
            position_id=position["id"],
        )
    )

    with pytest.raises(ValueError) as exc:
        service.simulate(request)

    assert getattr(exc.value, "code", None) == "invalid_request"


def test_validation_token_is_bound_to_the_resolved_session_scope(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    request = _request(
        _action("edit", "set_material_fields", entity_id=person["id"], core={"summary": "受伤"})
    )
    service = StoryEngineChangeService(store)
    first_scope = StoryQueryScope(project_id="alpha", session_id="session-one")
    other_scope = StoryQueryScope(project_id="alpha", session_id="session-two")
    preview = service.simulate(request, scope=first_scope)

    checked = service.validate_token(request, preview["validation_token"], scope=other_scope)

    assert checked["status"] == "validation_expired"


def test_contract_rejects_wrong_versions_unknown_fields_and_unknown_actions(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    service = StoryEngineChangeService(store)
    valid_action = _action("a", "set_material_fields", entity_id=person["id"], core={"summary": "新"})

    cases = (
        (_request(valid_action, version="story-engine.v9"), "unsupported_contract_version"),
        (_request({**valid_action, "metadata": {"anything": True}}), "invalid_request"),
        (_request(_action("x", "delete_entity", entity_id=person["id"])), "unsupported_action"),
    )
    for request, code in cases:
        with pytest.raises(ValueError) as exc:
            service.simulate(request)
        assert getattr(exc.value, "code", None) == code


def test_action_ids_and_field_writes_must_be_unique_across_the_changeset(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    service = StoryEngineChangeService(store)
    duplicate_id = _request(
        _action("same", "set_material_fields", entity_id=person["id"], core={"summary": "甲"}),
        _action("same", "set_material_fields", entity_id=person["id"], core={"name": "甲二"}),
    )
    duplicate_write = _request(
        _action("first", "set_material_fields", entity_id=person["id"], core={"summary": "一"}),
        _action("second", "set_material_fields", entity_id=person["id"], core={"summary": "二"}),
    )

    for request, code in ((duplicate_id, "duplicate_action_id"), (duplicate_write, "duplicate_field_write")):
        with pytest.raises(ValueError) as exc:
            service.simulate(request)
        assert getattr(exc.value, "code", None) == code


def test_missing_historical_position_and_invalid_references_are_blocked(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    service = StoryEngineChangeService(store)

    missing_position = service.simulate(
        _request(_action("event", "record_event", title="渡口冲突", occurrence="occurred"))
    )
    wrong_type = _request(
        _action("event", "record_event", title="渡口冲突", position_id=person["id"], occurrence="occurred")
    )
    with pytest.raises(ValueError) as exc:
        service.simulate(wrong_type)

    assert missing_position["status"] == "needs_position"
    assert any(item["code"] == "needs_position" for item in missing_position["diagnostics"])
    assert getattr(exc.value, "code", None) == "reference_type_mismatch"


def test_scope_denial_prevents_hidden_targets_from_entering_preview(tmp_path, monkeypatch):
    store = _store(tmp_path)
    hidden = store.create_entity(kind="character", name="秘密人物")
    viewer = store.create_entity(kind="character", name="读者")
    monkeypatch.setattr(
        store, "record_scope", lambda **kwargs: {"allowed": False, "reason": "scope_denied"}
    )
    request = _request(
        _action("edit", "set_material_fields", entity_id=hidden["id"], core={"summary": "秘密"})
    )

    with pytest.raises(ValueError) as exc:
        StoryEngineChangeService(store).simulate(
            request,
            scope=StoryQueryScope(project_id="alpha", viewer_entity_id=viewer["id"], filtered=True),
        )

    assert getattr(exc.value, "code", None) == "scope_denied"
    assert hidden["id"] not in str(exc.value)
    assert "秘密人物" not in str(exc.value)


def test_changeset_request_and_quote_budgets_are_utf8_and_explicit(tmp_path):
    store = _store(tmp_path)
    service = StoryEngineChangeService(store)
    oversized = _request(_action("event", "record_event", title="甲" * 30_000, position_id="missing"))
    assert len(json.dumps(oversized, ensure_ascii=False).encode("utf-8")) > 65_536

    with pytest.raises(ValueError) as exc:
        service.simulate(oversized)

    assert getattr(exc.value, "code", None) == "capacity_exceeded"
    over_quote_budget = _request(
        _action("event-1", "record_event", title="事件一", position_id="missing", evidence=[{"source": "chapter", "quote": "甲" * 4_001}]),
        _action("event-2", "record_event", title="事件二", position_id="missing", evidence=[{"source": "chapter", "quote": "乙" * 4_001}]),
    )

    with pytest.raises(ValueError) as quote_exc:
        service.simulate(over_quote_budget)

    assert getattr(quote_exc.value, "code", None) == "capacity_exceeded"


def test_complete_preview_byte_limit_rejects_without_truncating(tmp_path, monkeypatch):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    request = _request(
        _action("edit", "set_material_fields", entity_id=person["id"], core={"summary": "受伤"})
    )
    monkeypatch.setattr(story_engine_changes, "MAX_CHANGESET_PREVIEW_BYTES", 1)

    with pytest.raises(ValueError) as exc:
        StoryEngineChangeService(store).simulate(request)

    assert getattr(exc.value, "code", None) == "capacity_exceeded"


def test_validation_token_expires_when_a_negative_episode_predicate_changes(tmp_path):
    store = _store(tmp_path)
    left = store.create_entity(kind="character", name="甲")
    right = store.create_entity(kind="character", name="乙")
    relationship = store.create_relationship(
        source_entity_id=left["id"], target_entity_id=right["id"], relation_type="friend"
    )
    start = store.create_position(label="起", ordinal=1)
    end = store.create_position(label="止", ordinal=3)
    request = _request(
        _action(
            "episode", "record_relationship_episode", relationship_id=relationship["id"],
            status="ended", start_position_id=start["id"], end_position_id=end["id"],
        )
    )
    service = StoryEngineChangeService(store)
    preview = service.simulate(request)
    store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=start["id"], end_position_id=end["id"]
    )

    checked = service.validate_token(request, preview["validation_token"])

    assert checked["status"] == "validation_expired"
    assert any(item["code"] == "episode_overlap" for item in checked["diagnostics"])


def test_stage_persists_only_a_versioned_pending_changeset(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲")
    request = _request(
        _action("edit", "set_material_fields", entity_id=person["id"], core={"summary": "受伤"})
    )
    service = StoryEngineChangeService(store)

    staged = service.stage(
        request,
        idempotency_key="changeset-1",
        intent_category="chapter_analysis",
        actor="author:test-session",
    )

    assert staged["status"] == "pending"
    assert staged["kind"] == "story_changeset"
    assert store.get_entity(person["id"])["summary"] == ""
    proposal = store.get_proposal(staged["proposal_id"])
    assert proposal["kind"] == "story_changeset"
    assert proposal["actor"] == "author:test-session"
    assert proposal["payload"]["intent_category"] == "chapter_analysis"
    assert proposal["payload"]["source_fingerprint"] == staged["source_fingerprint"]
    assert any(
        row["type"] == "entity" and row["id"] == person["id"]
        for row in proposal["payload"]["read_set"]["records"]
    )


def test_hidden_reference_value_is_withheld_from_the_before_preview(tmp_path):
    store = _store(tmp_path)
    owner = store.create_entity(kind="character", name="视角人物")
    hidden_target = store.create_entity(kind="generic", name="未揭示的密匣")
    fields = MaterialFieldService(store)
    reference = fields.create_field("builtin:character", "私密关联", "reference")
    fields.write_values(owner["id"], {reference["id"]: hidden_target["id"]}, owner["revision_id"])
    service = StoryEngineChangeService(store)
    request = _request(
        _action(
            "edit-reference",
            "set_material_fields",
            entity_id=owner["id"],
            extensions={reference["id"]: None},
        )
    )

    preview = service.simulate(
        request, scope=StoryQueryScope(project_id="alpha", viewer_entity_id=owner["id"])
    )

    assert preview["status"] == "valid"
    before = preview["actions"][0]["before"]
    assert before["extensions"][reference["id"]] is None
    assert before["extensions_withheld"] == [reference["id"]]
    assert hidden_target["id"] not in json.dumps(preview, ensure_ascii=False)


def test_hidden_reference_target_cannot_be_added_from_a_pov_scope(tmp_path):
    store = _store(tmp_path)
    owner = store.create_entity(kind="character", name="视角人物")
    hidden_target = store.create_entity(kind="generic", name="未揭示的密匣")
    fields = MaterialFieldService(store)
    reference = fields.create_field("builtin:character", "私密关联", "reference")
    service = StoryEngineChangeService(store)
    request = _request(
        _action(
            "add-reference",
            "set_material_fields",
            entity_id=owner["id"],
            extensions={reference["id"]: hidden_target["id"]},
        )
    )

    with pytest.raises(ValueError) as exc:
        service.simulate(
            request, scope=StoryQueryScope(project_id="alpha", viewer_entity_id=owner["id"])
        )

    assert getattr(exc.value, "code", None) == "scope_denied"
    assert hidden_target["id"] not in str(exc.value)


def test_unknown_existing_relationship_episode_order_blocks_contradiction(tmp_path):
    store = _store(tmp_path)
    left = store.create_entity(kind="character", name="甲")
    right = store.create_entity(kind="character", name="乙")
    relationship = store.create_relationship(
        source_entity_id=left["id"], target_entity_id=right["id"], relation_type="friend"
    )
    unknown = store.create_position(label="无序阶段")
    known = store.create_position(label="已知阶段", ordinal=1)
    store.add_relationship_episode(
        relationship["id"], status="active", start_position_id=unknown["id"]
    )
    request = _request(
        _action(
            "contradiction",
            "record_relationship_episode",
            relationship_id=relationship["id"],
            status="ended",
            start_position_id=known["id"],
        )
    )

    preview = StoryEngineChangeService(store).simulate(request)

    assert preview["status"] == "blocked"
    assert preview["diagnostics"][0]["code"] == "validation_blocked"
