import json

import pytest

from backend.story_state import StoryStateStore
from backend.story_engine_queries import StoryEngineQueryService, StoryQueryScope


def test_query_marks_current_values_unanchored_and_reuses_explicit_timeline(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物", summary="暂住渡口")
    position = store.create_position(label="渡口事件后", ordinal=20)
    event = store.create_event(
        title="灯标熄灭",
        summary="有人切断了灯标",
        position_id=position["id"],
        evidence=[{"source": "chapter:3", "locator": "第2段", "quote": "灯标熄灭"}],
    )
    storyline = store.create_thread(title="失踪的账簿", entity_ids=[person["id"]])
    store.add_thread_node(
        storyline["id"], stage="progress", event_id=event["id"], position_id=position["id"]
    )

    service = StoryEngineQueryService(store)
    current = service.query_state(person["id"])
    historical = service.query_state(person["id"], position_id=position["id"])

    assert current["schema_version"] == "story-engine.v1"
    assert current["domains"]["canonical"]["time_status"] == "unanchored"
    assert historical["domains"]["canonical"]["time_status"] == "known"
    assert historical["domains"]["canonical"]["timeline"]["position"]["id"] == position["id"]
    projected = historical["domains"]["canonical"]["timeline"]["events"]
    assert [row["event"]["id"] for row in projected] == [event["id"]]
    assert "evidence" not in projected[0]["event"]
    assert "file_evidence" in historical["coverage"]["unsupported_dimensions"]
    assert historical["coverage"]["truncated"] is False


def test_pov_query_filters_canonical_facts_before_returning_the_projection(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    target = store.create_entity(kind="character", name="示例人物")
    viewer = store.create_entity(kind="character", name="苏荷")
    position = store.create_position(label="渡口")
    secret = store.create_fact(
        subject_entity_id=target["id"], predicate="hides", object_value="密钥藏在船舱"
    )
    scope = StoryQueryScope(
        project_id="alpha",
        viewer_entity_id=viewer["id"],
        story_position_id=position["id"],
        reader_position_id=position["id"],
        filtered=True,
    )

    result = StoryEngineQueryService(store).query_state(
        target["id"], position_id=position["id"], scope=scope
    )

    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True)
    assert secret["id"] not in encoded
    assert "密钥藏在船舱" not in encoded
    assert result["domains"]["canonical"]["timeline"]["untimed_facts"] == []
    assert "withheld_count" not in result["coverage"]


def test_query_rejects_a_scope_from_another_project_without_reading_records(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    scope = StoryQueryScope(project_id="beta")

    with pytest.raises(ValueError, match="scope_denied"):
        StoryEngineQueryService(store).query_state(person["id"], scope=scope)


def test_query_keeps_cognition_disclosure_and_pending_proposals_in_separate_domains(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    position = store.create_position(label="身份揭露", ordinal=20)
    fact = store.create_fact(
        subject_entity_id=person["id"], predicate="identity", object_value="守灯人"
    )
    cognition = store.record_cognition(
        person["id"], record_type="fact", record_id=fact["id"],
        stance="knows", content="我就是守灯人",
    )
    disclosure = store.record_disclosure(
        record_type="fact", record_id=fact["id"], position_id=position["id"]
    )
    proposal = store.create_proposal(
        kind="entity_update",
        payload={"entity_id": person["id"], "changes": {"summary": "候选简介"}},
        source_revision=person["revision_id"],
        affected={"entity_id": person["id"]},
        operation_id="session-1:turn-1:proposal-1",
    )

    result = StoryEngineQueryService(store).query_state(
        person["id"], position_id=position["id"]
    )
    domains = result["domains"]

    assert [row["id"] for row in domains["cognition"]] == [cognition["id"]]
    assert [row["id"] for row in domains["reader_disclosure"]] == [disclosure["id"]]
    assert [row["id"] for row in domains["pending_proposals"]] == [proposal["id"]]
    assert "content" not in domains["canonical"]
    assert "守灯人" not in json.dumps(domains["reader_disclosure"], ensure_ascii=False)
    assert result["coverage"]["unsupported_dimensions"] == ["file_evidence"]
    assert any(row["record_type"] == "cognition" for row in result["source_versions"])
    assert any(row["record_type"] == "disclosure" for row in result["source_versions"])
    assert any(row["record_type"] == "proposal" for row in result["source_versions"])


def test_pov_query_does_not_return_cognition_or_future_disclosure_for_hidden_records(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    target = store.create_entity(kind="character", name="示例人物")
    viewer = store.create_entity(kind="character", name="苏荷")
    early = store.create_position(label="初见", ordinal=10)
    future = store.create_position(label="真相揭露", ordinal=50)
    secret = store.create_fact(
        subject_entity_id=target["id"], predicate="identity", object_value="就是凶手"
    )
    cognition = store.record_cognition(
        viewer["id"], record_type="fact", record_id=secret["id"],
        stance="unaware", content="苏荷尚不知道示例人物的身份",
    )
    disclosure = store.record_disclosure(
        record_type="fact", record_id=secret["id"], position_id=future["id"]
    )
    scope = StoryQueryScope(
        project_id="alpha", viewer_entity_id=viewer["id"],
        story_position_id=early["id"], reader_position_id=early["id"], filtered=True,
    )

    result = StoryEngineQueryService(store).query_state(
        target["id"], position_id=early["id"], scope=scope
    )
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True)

    assert secret["id"] not in encoded
    assert cognition["id"] not in encoded
    assert disclosure["id"] not in encoded
    assert "凶手" not in encoded
    assert "尚不知道" not in encoded
    assert "excluded" not in result["coverage"]


def test_story_engine_query_uses_a_bounded_proposal_page(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    for index in range(3):
        store.create_proposal(
            kind="entity_update",
            payload={"entity_id": person["id"], "changes": {"summary": f"候选{index}"}},
            source_revision=person["revision_id"],
            affected={"entity_id": person["id"]},
            operation_id=f"session-1:turn-1:proposal-{index}",
        )

    page = store.list_proposals(status="pending", limit=1, offset=1)

    assert len(page) == 1


def test_disclosure_projection_caps_rows_scanned_across_all_related_records(
    tmp_path, monkeypatch
):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    reader_position = store.create_position(label="尚未揭露", ordinal=10)
    future_position = store.create_position(label="之后揭露", ordinal=20)
    store.add_position_precedence(
        before_position_id=reader_position["id"],
        after_position_id=future_position["id"],
    )
    scanned_rows = 0

    def list_disclosures(*, record_type, record_id, audience, limit, offset=0):
        nonlocal scanned_rows
        rows = [
            {
                "id": f"disclosure-{record_id}-{index}",
                "record_type": record_type,
                "record_id": record_id,
                "audience": audience,
                "position_id": future_position["id"],
                "revision_id": str(index),
            }
            for index in range(100)
        ]
        page = rows[offset : offset + limit]
        scanned_rows += len(page)
        return page

    monkeypatch.setattr(store, "list_disclosures", list_disclosures)
    related = {("fact", f"fact-{index}") for index in range(3)}

    visible, truncated = StoryEngineQueryService(store)._disclosure_projection(
        related,
        StoryQueryScope(project_id="alpha"),
        reader_position_id=reader_position["id"],
        limit=200,
    )

    assert visible == []
    assert scanned_rows <= 200
    assert truncated is True


def test_composite_query_reads_every_database_domain_in_one_transaction(tmp_path, monkeypatch):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    observed = set()
    for method_name in ("list_cognitions", "list_disclosures", "list_proposals"):
        original = getattr(store, method_name)

        def checked(*args, _name=method_name, _original=original, **kwargs):
            assert store._transaction_connection.get() is not None, _name
            observed.add(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(store, method_name, checked)

    StoryEngineQueryService(store).query_state(person["id"])

    assert observed == {"list_cognitions", "list_disclosures", "list_proposals"}


def test_query_preserves_incomparable_field_history_as_conflict(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    person = store.create_entity(kind="character", name="示例人物", summary="渡口旅人")
    north = store.create_position(label="北岸", ordinal=10)
    south = store.create_position(label="南岸", ordinal=20)
    convergence = store.create_position(label="会合", ordinal=30)
    store.add_position_precedence(
        before_position_id=north["id"], after_position_id=convergence["id"]
    )
    store.add_position_precedence(
        before_position_id=south["id"], after_position_id=convergence["id"]
    )
    for position, value in ((north, "携带地图"), (south, "空手")):
        store.record_story_state_changes(
            entity_id=person["id"],
            effective_position_id=position["id"],
            changes=[
                {
                    "field_kind": "core",
                    "field_id": "summary",
                    "before": "渡口旅人",
                    "after": value,
                }
            ],
        )

    result = StoryEngineQueryService(store).query_state(
        person["id"], position_id=convergence["id"]
    )
    fields = result["domains"]["canonical"]["timeline"]["entity_state"]["fields"]
    summary = next(row for row in fields if row["field_id"] == "summary")

    assert summary["status"] == "conflict"
    assert summary["value"] is None
    assert result["domains"]["canonical"]["time_status"] == "known"


def test_query_cursor_pages_cognition_and_expires_when_its_source_changes(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    facts = [
        store.create_fact(
            subject_entity_id=person["id"], predicate=f"secret_{index}", object_value=f"秘密{index}"
        )
        for index in range(3)
    ]
    for index, fact in enumerate(facts):
        store.record_cognition(
            person["id"], record_type="fact", record_id=fact["id"],
            stance="knows", content=f"知道秘密{index}",
        )
    service = StoryEngineQueryService(store)

    first = service.query_state(person["id"], limit=2)
    assert len(first["domains"]["cognition"]) == 2
    assert first["coverage"]["next_cursor"]
    second = service.query_state(
        person["id"], limit=2, cursor=first["coverage"]["next_cursor"]
    )
    assert len(second["domains"]["cognition"]) == 1
    assert second["domains"]["cognition"][0]["id"] not in {
        row["id"] for row in first["domains"]["cognition"]
    }
    assert second["query_fingerprint"] == first["query_fingerprint"]
    assert second["coverage"]["next_cursor"] is None

    expiring = service.query_state(person["id"], limit=1)
    store.record_cognition(
        person["id"], record_type="fact", record_id=facts[0]["id"],
        stance="misbelieves", content="来源在分页中改变",
    )
    with pytest.raises(ValueError, match="source_stale"):
        service.query_state(
            person["id"], limit=1, cursor=expiring["coverage"]["next_cursor"]
        )


def test_pov_projection_drops_unscoped_entity_state_fields(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    target = store.create_entity(kind="character", name="示例人物", summary="河边的旅人")
    viewer = store.create_entity(kind="character", name="苏荷")
    position = store.create_position(label="渡口之后", ordinal=30)
    store.record_story_state_changes(
        entity_id=target["id"],
        effective_position_id=position["id"],
        changes=[
            {
                "field_kind": "core",
                "field_id": "summary",
                "before": "河边的旅人",
                "after": "秘密身份是失踪王子",
            }
        ],
    )
    scope = StoryQueryScope(
        project_id="alpha",
        viewer_entity_id=viewer["id"],
        story_position_id=position["id"],
        reader_position_id=position["id"],
        filtered=True,
    )

    result = StoryEngineQueryService(store).query_state(
        target["id"], position_id=position["id"], scope=scope
    )
    timeline = result["domains"]["canonical"]["timeline"]
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True)

    assert "秘密身份是失踪王子" not in encoded
    assert timeline["entity_state"]["fields"] == []
    assert timeline["entity_state"]["state"] == "unknown"


def test_query_does_not_pass_unverified_file_evidence_through_to_the_agent(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    person = store.create_entity(kind="character", name="示例人物")
    position = store.create_position(label="渡口之后", ordinal=30)
    event = store.create_event(
        title="灯标熄灭",
        position_id=position["id"],
        evidence=[{"source": "chapters/04.md", "locator": "段落 3", "quote": "旧摘录秘密"}],
    )
    thread = store.create_thread(title="失踪的账簿", entity_ids=[person["id"]])
    store.add_thread_node(
        thread["id"],
        stage="progress",
        event_id=event["id"],
        position_id=position["id"],
        evidence=[{"source": "chapters/04.md", "locator": "段落 3", "quote": "节点旧摘录"}],
    )

    result = StoryEngineQueryService(store).query_state(
        person["id"], position_id=position["id"]
    )
    timeline_event = result["domains"]["canonical"]["timeline"]["events"][0]
    encoded = json.dumps(result, ensure_ascii=False)

    assert "旧摘录秘密" not in encoded
    assert "节点旧摘录" not in encoded
    assert "file_evidence" in result["coverage"]["unsupported_dimensions"]
    assert timeline_event["storyline_refs"][0].get("evidence", []) == []
