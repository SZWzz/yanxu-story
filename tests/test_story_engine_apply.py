from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from backend.story_engine_changes import SCHEMA_VERSION, StoryEngineChangeService
from backend.story_material_operations import get_operation
from backend.story_material_field_service import MaterialFieldService
from backend.story_documents import ChapterDocumentAdapter
from backend.story_review import ReviewError, ReviewService
from backend.story_state import StoryStateStore


def _store(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    return store


def _action(action_id: str, action_type: str, **values):
    return {"action_id": action_id, "type": action_type, **values}


def _request(*actions):
    return {"schema_version": SCHEMA_VERSION, "actions": list(actions)}


def _six_action_fixture(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="渡口前完好")
    knower = store.create_entity(kind="character", name="乙")
    position = store.create_position(label="渡口", ordinal=1)
    relationship = store.create_relationship(
        source_entity_id=person["id"], target_entity_id=knower["id"], relation_type="friend"
    )
    target_event = store.create_event(title="灯标熄灭", position_id=position["id"])
    thread = store.create_thread(title="渡口线索")
    request = _request(
        _action("material", "set_material_fields", entity_id=person["id"], core={"summary": "渡口受伤"}),
        _action(
            "event", "record_event", title="失去灯标", summary="雾中灯标熄灭",
            position_id=position["id"], occurrence="occurred", participant_entity_ids=[person["id"]],
        ),
        _action(
            "episode", "record_relationship_episode", relationship_id=relationship["id"],
            status="ended", start_position_id=position["id"], notes="互信破裂",
        ),
        _action(
            "cognition", "record_cognition", knower_entity_id=knower["id"],
            record_type="event", record_id=target_event["id"], stance="believes",
            content="甲是主动离开", from_position_id=position["id"],
        ),
        _action(
            "disclosure", "record_disclosure", record_type="entity", record_id=person["id"],
            audience="reader", position_id=position["id"],
        ),
        _action(
            "storyline", "link_storyline_event", thread_id=thread["id"],
            event_id=target_event["id"], stage="progress", position_id=position["id"],
        ),
    )
    return store, person, knower, position, relationship, target_event, thread, request


def _stage(store, request, *, notes_root=None):
    return StoryEngineChangeService(store, notes_root=notes_root).stage(
        request,
        idempotency_key="changeset-apply-test",
        intent_category="explicit_write",
        actor="author:test-session",
    )


def test_review_applies_six_action_changeset_with_one_story_commit(tmp_path):
    store, person, knower, position, relationship, target_event, thread, request = _six_action_fixture(tmp_path)
    staged = _stage(store, request)
    before_commits = {row["id"] for row in store.list_commits()}

    result = ReviewService(store).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="渡口连锁变化", author="author:test-session"
    )

    assert result["proposal"]["status"] == "committed"
    assert {row["id"] for row in store.list_commits()} - before_commits == {result["commit"]["id"]}
    receipt = get_operation(store, f"story_changeset:{staged['proposal_id']}")
    assert receipt is not None
    assert receipt["status"] == "completed"
    assert receipt["result"]["commit_id"] == result["commit"]["id"]
    assert store.get_entity(person["id"])["summary"] == "渡口受伤"
    events = store.list_events()
    created = next(item for item in events if item["title"] == "失去灯标")
    assert created["metadata"]["participant_entity_ids"] == [person["id"]]
    episodes = store.list_relationship_episodes(relationship["id"])
    assert any(item["status"] == "ended" and item["start_position_id"] == position["id"] for item in episodes)
    assert store.list_cognitions(knower_entity_id=knower["id"], record_id=target_event["id"])
    assert store.list_disclosures(record_type="entity", record_id=person["id"], audience="reader")
    nodes = store.list_thread_nodes(thread["id"])
    assert any(item["event_id"] == target_event["id"] and item["stage"] == "progress" for item in nodes)

    replayed = ReviewService(store).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="渡口连锁变化", author="author:test-session"
    )
    assert replayed["replayed"] is True
    assert replayed["commit"]["id"] == result["commit"]["id"]
    assert {row["id"] for row in store.list_commits()} - before_commits == {result["commit"]["id"]}
    with pytest.raises(ReviewError, match="operation_id_conflict"):
        ReviewService(store).commit_agent_proposal(
            proposal_id=staged["proposal_id"], message="换了参数", author="author:test-session"
        )


def test_failure_after_second_domain_write_rolls_back_everything(tmp_path, monkeypatch):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    position = store.create_position(label="渡口", ordinal=1)
    request = _request(
        _action("material", "set_material_fields", entity_id=person["id"], core={"summary": "新摘要"}),
        _action(
            "disclosure", "record_disclosure", record_type="entity", record_id=person["id"],
            audience="reader", position_id=position["id"],
        ),
    )
    staged = _stage(store, request)
    before_commits = {row["id"] for row in store.list_commits()}
    original = store.record_disclosure

    def write_then_fail(**values):
        original(**values)
        raise RuntimeError("injected failure after the second domain write")

    monkeypatch.setattr(store, "record_disclosure", write_then_fail)
    with pytest.raises(RuntimeError, match="injected failure"):
        ReviewService(store).commit_agent_proposal(
            proposal_id=staged["proposal_id"], message="must roll back", author="author:test-session"
        )

    assert store.get_entity(person["id"])["summary"] == "旧摘要"
    assert store.list_disclosures(record_type="entity", record_id=person["id"], audience="reader") == []
    assert store.get_proposal(staged["proposal_id"])["status"] == "pending"
    assert {row["id"] for row in store.list_commits()} == before_commits
    assert get_operation(store, f"story_changeset:{staged['proposal_id']}") is None


def test_changeset_is_refused_when_its_read_set_has_moved(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    request = _request(
        _action("material", "set_material_fields", entity_id=person["id"], core={"summary": "新摘要"})
    )
    staged = _stage(store, request)
    current = store.get_entity(person["id"])
    store.update_entity(person["id"], expected_revision_id=current["revision_id"], summary="并发修改")

    with pytest.raises(ReviewError, match="validation_expired"):
        ReviewService(store).commit_agent_proposal(
            proposal_id=staged["proposal_id"], message="stale changeset", author="author:test-session"
        )

    assert store.get_entity(person["id"])["summary"] == "并发修改"
    assert store.get_proposal(staged["proposal_id"])["status"] == "pending"
    assert store.list_commits() == []
    assert get_operation(store, f"story_changeset:{staged['proposal_id']}") is None


def test_simultaneous_changeset_adoption_commits_once(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    staged = _stage(
        store,
        _request(_action("summary", "set_material_fields", entity_id=person["id"], core={"summary": "新摘要"})),
    )
    second_store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    start = Barrier(2)

    def adopt(target_store):
        start.wait(timeout=5)
        return ReviewService(target_store).commit_agent_proposal(
            proposal_id=staged["proposal_id"],
            message="并发采用",
            author="author:test-session",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(adopt, target_store) for target_store in (store, second_store)]
        results = [future.result(timeout=10) for future in futures]

    assert len({result["commit"]["id"] for result in results}) == 1
    assert sorted(result["replayed"] for result in results) == [False, True]
    assert store.get_entity(person["id"])["summary"] == "新摘要"
    assert store.get_proposal(staged["proposal_id"])["status"] == "committed"
    assert len(store.list_commits()) == 1
    assert get_operation(store, f"story_changeset:{staged['proposal_id']}")["status"] == "completed"


def test_material_fields_write_core_profile_extensions_and_position_history_atomically(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    position = store.create_position(label="渡口", ordinal=1)
    field = MaterialFieldService(store).create_field("builtin:character", "袖口颜色", "text")
    request = _request(
        _action(
            "material",
            "set_material_fields",
            entity_id=person["id"],
            core={"summary": "新摘要"},
            profile={"builtin:appearance": "衣袖染红"},
            extensions={field["id"]: "暗红"},
            effective_position_id=position["id"],
        )
    )
    staged = _stage(store, request)

    result = ReviewService(store).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="补齐渡口后的资料", author="author:test-session"
    )

    assert store.get_entity(person["id"])["summary"] == "新摘要"
    assert store.get_character_profile(person["id"])["profile"]["appearance"] == "衣袖染红"
    assert MaterialFieldService(store).read_values(person["id"])["values"][field["id"]] == "暗红"
    changes = store.list_story_state_changes(person["id"])
    assert {(item["field_kind"], item["field_id"], item["after"]) for item in changes} == {
        ("core", "summary", "新摘要"),
        ("profile", "builtin:appearance", "衣袖染红"),
        ("extension", field["id"], "暗红"),
    }
    assert result["proposal"]["status"] == "committed"


def test_material_change_without_linked_documents_needs_no_document_batch(tmp_path):
    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    request = _request(
        _action("material", "set_material_fields", entity_id=person["id"], core={"summary": "新摘要"})
    )
    staged = _stage(store, request, notes_root=notes_root)
    result = ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="unlinked change", author="author:test-session"
    )

    assert store.get_entity(person["id"])["summary"] == "新摘要"
    assert store.get_proposal(staged["proposal_id"])["status"] == "committed"
    assert result["document_sync"]["sync_status"] == "not_required"
    assert list(notes_root.iterdir()) == []


def test_review_coalesces_linked_entity_changes_into_one_document_sync(tmp_path):
    from backend.document_store import DocumentStore
    from backend.story_record_markdown import (
        _persist_story_record_source,
        _story_entity_document_block,
        story_record_document_path,
    )

    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    blocks = []
    entity_ids = []
    path = None
    for name, summary in (("甲", "旧摘要甲"), ("乙", "旧摘要乙")):
        entity = store.create_entity(kind="character", name=name, summary=summary)
        entity = _persist_story_record_source(store, "entity", entity)
        module, _section, _marker, block = _story_entity_document_block(entity)
        assert module == "entities"
        path = story_record_document_path("entity", entity)
        blocks.append(block)
        entity_ids.append(entity["id"])
    document = notes_root / path
    document.write_text("作者段落\n\n" + "\n\n".join(blocks) + "\n", encoding="utf-8")

    request = _request(
        _action("entity-a", "set_material_fields", entity_id=entity_ids[0], core={"summary": "新摘要甲"}),
        _action("entity-b", "set_material_fields", entity_id=entity_ids[1], core={"summary": "新摘要乙"}),
    )
    staged = _stage(store, request, notes_root=notes_root)

    result = ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="同步两份人物资料", author="author:test-session"
    )

    synced = document.read_text(encoding="utf-8")
    assert result["document_sync"]["sync_status"] == "applied"
    assert "作者段落" in synced
    assert "新摘要甲" in synced and "新摘要乙" in synced
    assert synced.count(f"<!-- storyide:entity:{entity_ids[0]} -->") == 1
    assert synced.count(f"<!-- storyide:entity:{entity_ids[1]} -->") == 1
    assert store.get_entity(entity_ids[0])["summary"] == "新摘要甲"
    assert store.get_entity(entity_ids[1])["summary"] == "新摘要乙"
    batches = DocumentStore(store).list_story_engine_batches()
    assert len(batches) == 1
    assert batches[0]["status"] == "applied"
    assert len(batches[0]["manifest"]["files"]) == 1


def test_story_changeset_document_receipt_reconciles_its_agent_operation(tmp_path):
    import asyncio

    from backend.agent_service import AgentService
    from backend.agent_store import AgentStore
    from backend.document_store import DocumentStore
    from backend.story_material_operations import get_operation
    from backend.story_record_markdown import (
        _persist_story_record_source,
        _story_entity_document_block,
        story_record_document_path,
    )

    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    person = _persist_story_record_source(store, "entity", person)
    module, _section, _marker, block = _story_entity_document_block(person)
    assert module == "entities"
    note_path = story_record_document_path("entity", person)
    document = notes_root / note_path
    document.write_text("作者段落\n\n" + block + "\n", encoding="utf-8")

    staged = _stage(
        store,
        _request(_action("summary", "set_material_fields", entity_id=person["id"], core={"summary": "新摘要"})),
        notes_root=notes_root,
    )
    proposal = store.get_proposal(staged["proposal_id"])
    journal = AgentStore(store)
    session = journal.create_session()
    turn = journal.create_turn(session["id"], request_id="story-changeset-apply", prompt="采用故事变更集")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="story-changeset-apply")
    assert attempt is not None
    operation_id = "agent-operation-story-changeset"
    operation_args_hash = "agent-operation-arguments-hash"
    journal.create_operation(
        operation_id=operation_id,
        turn_id=turn["id"],
        attempt_id=attempt["id"],
        tool_call_id="apply-call",
        tool_name="apply_story_proposals",
        args_hash=operation_args_hash,
        status="outcome_unknown",
        preview={
            "proposal_ids": [staged["proposal_id"]],
            "approval_baseline": {
                "proposal_versions": {staged["proposal_id"]: proposal["payload_hash"]}
            },
        },
    )

    applied = ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=staged["proposal_id"],
        message="作者采用故事变更集",
        author="agent-authorized",
        agent_operation_id=operation_id,
        agent_operation_args_hash=operation_args_hash,
    )
    batch = DocumentStore(store).get_story_engine_batch(
        f"story_engine_documents:{staged['proposal_id']}"
    )
    receipt = get_operation(store, f"story_changeset:{staged['proposal_id']}")
    assert applied["document_sync"]["sync_status"] == "applied"
    assert batch["manifest"]["agent_operation_id"] == operation_id
    assert batch["manifest"]["agent_operation_args_hash"] == operation_args_hash
    assert receipt["result"]["agent_operation_id"] == operation_id
    assert receipt["result"]["agent_operation_args_hash"] == operation_args_hash

    service = AgentService(
        lambda _project_id: store,
        lambda _project_id: notes_root,
        workspace_root_provider=lambda _project_id: notes_root,
    )
    reconciled = asyncio.run(
        service.reconcile_operation(
            "alpha", session["id"], turn["id"], operation_id, decision="applied"
        )
    )["operation"]
    assert reconciled["status"] == "reconciled"
    assert reconciled["result"]["reconciled_as"] == "applied"
    assert reconciled["result"]["applied"][0]["commit_id"] == applied["commit"]["id"]
    assert reconciled["result"]["document_sync"]["sync_status"] == "applied"
    assert store.get_entity(person["id"])["summary"] == "新摘要"
    assert "新摘要" in document.read_text(encoding="utf-8")
    assert len(store.list_commits()) == 1


def test_a_real_precommit_process_crash_reconciles_agent_changeset_as_not_applied(tmp_path):
    import asyncio
    import json
    from pathlib import Path

    from child_process import run_python_child
    from backend.agent_service import AgentService
    from backend.agent_store import AgentStore
    from backend.document_store import DocumentStore
    from backend.story_material_operations import get_operation

    vault = tmp_path / "precommit-agent-vault"
    notes_root = tmp_path / "precommit-agent-notes"
    child = r'''
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from backend.agent_store import AgentStore
from backend.story_engine_changes import StoryEngineChangeService
from backend.story_engine_recovery import StoryEngineDocumentCoordinator
from backend.story_record_markdown import (
    _persist_story_record_source,
    _story_entity_document_block,
    story_record_document_path,
)
from backend.story_review import ReviewService
from backend.story_state import StoryStateStore

vault = Path(sys.argv[2])
notes_root = Path(sys.argv[3])
notes_root.mkdir(parents=True, exist_ok=True)
catalog = StoryStateStore(vault, project_id="default")
catalog.create_project(project_id="alpha", name="alpha")
store = StoryStateStore(vault, project_id="alpha")
person = store.create_entity(kind="character", name="甲", summary="旧摘要")
person = _persist_story_record_source(store, "entity", person)
_module, _section, _marker, block = _story_entity_document_block(person)
relative_path = story_record_document_path("entity", person)
document = notes_root / relative_path
document.parent.mkdir(parents=True, exist_ok=True)
document.write_text("作者段落\n\n" + block + "\n", encoding="utf-8")
staged = StoryEngineChangeService(store, notes_root=str(notes_root)).stage(
    {
        "schema_version": "story-engine.v1",
        "actions": [{
            "action_id": "summary",
            "type": "set_material_fields",
            "entity_id": person["id"],
            "core": {"summary": "新摘要"},
        }],
    },
    idempotency_key="precommit-candidate",
    intent_category="explicit_write",
    actor="agent:test-session",
)
proposal = store.get_proposal(staged["proposal_id"])
journal = AgentStore(store)
session = journal.create_session()
turn = journal.create_turn(session["id"], request_id="story-changeset-precommit", prompt="采用候选")
attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="story-changeset-precommit")
operation_id = "agent-operation-story-changeset-precommit"
operation_args_hash = "agent-operation-precommit-args-hash"
journal.create_operation(
    operation_id=operation_id,
    turn_id=turn["id"],
    attempt_id=attempt["id"],
    tool_call_id="apply-call",
    tool_name="apply_story_proposals",
    args_hash=operation_args_hash,
    status="outcome_unknown",
    preview={
        "proposal_ids": [staged["proposal_id"]],
        "approval_baseline": {
            "proposal_versions": {staged["proposal_id"]: proposal["payload_hash"]}
        },
    },
)
(notes_root / "agent-operation.json").write_text(
    json.dumps({"session_id": session["id"], "turn_id": turn["id"], "operation_id": operation_id}),
    encoding="utf-8",
)
def crash_before_database_apply(_manifest):
    os._exit(70)
StoryEngineDocumentCoordinator._verify_before_images = lambda self, manifest: crash_before_database_apply(manifest)
ReviewService(store, notes_root=notes_root).commit_agent_proposal(
    proposal_id=staged["proposal_id"],
    message="作者采用故事变更集",
    author="agent-authorized",
    agent_operation_id=operation_id,
    agent_operation_args_hash=operation_args_hash,
)
os._exit(71)
'''

    result = run_python_child(
        ["-c", child, str(Path(__file__).resolve().parents[1]), str(vault), str(notes_root)],
        timeout=30,
    )
    assert result.returncode == 70, result.stdout + result.stderr

    reopened = StoryStateStore(vault, project_id="alpha")
    operation_ref = json.loads((notes_root / "agent-operation.json").read_text(encoding="utf-8"))
    journal = AgentStore(reopened)
    operation = journal.get_operation(operation_ref["operation_id"])
    proposal_id = operation["preview"]["proposal_ids"][0]
    assert reopened.get_proposal(proposal_id)["status"] == "pending"

    service = AgentService(
        lambda _project_id: reopened,
        lambda _project_id: notes_root,
        workspace_root_provider=lambda _project_id: notes_root,
    )
    reconciled = asyncio.run(
        service.reconcile_operation(
            "alpha",
            operation_ref["session_id"],
            operation_ref["turn_id"],
            operation_ref["operation_id"],
            decision="not_applied",
        )
    )["operation"]

    assert reconciled["status"] == "reconciled"
    assert reconciled["result"]["reconciled_as"] == "not_applied"
    assert reopened.get_proposal(proposal_id)["status"] == "pending"
    assert get_operation(reopened, f"story_changeset:{proposal_id}") is None
    assert reopened.list_commits() == []
    batch = DocumentStore(reopened).get_story_engine_batch(
        f"story_engine_documents:{proposal_id}"
    )
    assert batch["status"] == "failed"
    assert batch["error_code"] == "database_not_committed"
    markdown = next(notes_root.rglob("*.md")).read_text(encoding="utf-8")
    assert "旧摘要" in markdown
    assert "新摘要" not in markdown


def test_author_review_uses_same_document_batch_and_replays_it(tmp_path):
    from backend.story_record_markdown import (
        _persist_story_record_source,
        _story_entity_document_block,
        story_record_document_path,
    )

    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    entity = store.create_entity(kind="character", name="甲", summary="旧摘要")
    entity = _persist_story_record_source(store, "entity", entity)
    module, _section, _marker, block = _story_entity_document_block(entity)
    assert module == "entities"
    document = notes_root / story_record_document_path("entity", entity)
    document.write_text("作者前言\n\n" + block + "\n", encoding="utf-8")
    chapter = ChapterDocumentAdapter(notes_root, store).create(
        note_path="chapters/opening.md",
        title="开场",
        content="甲来到渡口。",
        status="drafting",
        contract={"objective": "确认渡口线索"},
    )
    review = ReviewService(store, notes_root=notes_root)
    staged = _stage(
        store,
        _request(
            _action("summary", "set_material_fields", entity_id=entity["id"], core={"summary": "新摘要"})
        ),
        notes_root=notes_root,
    )
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )

    result = review.commit(
        audit_id=audit["id"],
        message="审阅后同步资料",
        idempotency_key="story-review-doc-batch",
        selected_proposal_ids=[staged["proposal_id"]],
        author="author:test-session",
    )
    replay = review.commit(
        audit_id=audit["id"],
        message="审阅后同步资料",
        idempotency_key="story-review-doc-batch",
        selected_proposal_ids=[staged["proposal_id"]],
        author="author:test-session",
    )

    assert result["document_sync"]["sync_status"] == "applied"
    assert replay["document_sync"]["sync_status"] == "applied"
    assert replay["replayed"] is True
    assert replay["commit"]["id"] == result["commit"]["id"]
    assert store.get_entity(entity["id"])["summary"] == "新摘要"
    assert "作者前言" in document.read_text(encoding="utf-8")


def test_committed_proposal_with_failed_document_batch_becomes_unknown_and_blocks_reads(tmp_path):
    from backend.document_store import DocumentStore
    from backend.story_engine_queries import StoryEngineQueryError, StoryEngineQueryService

    store = _store(tmp_path)
    person = store.create_entity(kind="character", name="甲", summary="旧摘要")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    staged = _stage(
        store,
        _request(
            _action("summary", "set_material_fields", entity_id=person["id"], core={"summary": "新摘要"})
        ),
        notes_root=notes_root,
    )
    operation_id = f"story_engine_documents:{staged['proposal_id']}"
    journal = DocumentStore(store)
    batch = journal.begin_story_engine_batch(
        operation_id,
        args_hash="inconsistent-batch-args",
        manifest={
            "affected_records": [f"entity:{person['id']}"],
            "files": [],
        },
    )
    journal.update_story_engine_batch(
        operation_id,
        args_hash=batch["args_hash"],
        expected_statuses=("running",),
        status="failed",
        manifest=batch["manifest"],
        error_code="injected_database_failure",
    )
    store.set_proposal_status(staged["proposal_id"], "committed")

    with pytest.raises(ReviewError, match="outcome_unknown"):
        ReviewService(store, notes_root=notes_root).commit_agent_proposal(
            proposal_id=staged["proposal_id"],
            message="repair inconsistent state",
            author="author:test-session",
        )

    assert journal.get_story_engine_batch(operation_id)["status"] == "outcome_unknown"
    with pytest.raises(StoryEngineQueryError) as blocked:
        StoryEngineQueryService(store).query_state(person["id"])
    assert blocked.value.code == "sync_pending"


def test_document_planner_merges_story_and_extension_files_for_multiple_entities(tmp_path):
    from backend.document_store import DocumentStore
    from backend.story_record_markdown import (
        _persist_story_record_source,
        _story_entity_document_block,
        story_record_document_path,
    )

    store = _store(tmp_path)
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    field = MaterialFieldService(store).create_field("builtin:character", "袖口颜色", "text")
    blocks = []
    entity_ids = []
    path = None
    for name, summary in (("甲", "旧摘要甲"), ("乙", "旧摘要乙")):
        entity = store.create_entity(kind="character", name=name, summary=summary)
        entity = _persist_story_record_source(store, "entity", entity)
        module, _section, _marker, block = _story_entity_document_block(entity)
        assert module == "entities"
        path = story_record_document_path("entity", entity)
        blocks.append(block)
        entity_ids.append(entity["id"])
    story_document = notes_root / path
    story_document.write_text("作者段落\n\n" + "\n\n".join(blocks) + "\n", encoding="utf-8")

    request = _request(
        _action(
            "entity-a", "set_material_fields", entity_id=entity_ids[0],
            core={"summary": "新摘要甲"}, extensions={field["id"]: "暗红"},
        ),
        _action(
            "entity-b", "set_material_fields", entity_id=entity_ids[1],
            core={"summary": "新摘要乙"}, extensions={field["id"]: "深蓝"},
        ),
    )
    staged = _stage(store, request, notes_root=notes_root)

    result = ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="同步两类资料文档", author="author:test-session"
    )

    extension_document = notes_root / "自定义资料.md"
    assert result["document_sync"]["sync_status"] == "applied"
    assert "新摘要甲" in story_document.read_text(encoding="utf-8")
    assert "新摘要乙" in story_document.read_text(encoding="utf-8")
    extension_text = extension_document.read_text(encoding="utf-8")
    assert "暗红" in extension_text and "深蓝" in extension_text
    assert extension_text.count(f"<!-- storyide:material_extension:{entity_ids[0]} -->") == 1
    assert extension_text.count(f"<!-- storyide:material_extension:{entity_ids[1]} -->") == 1
    batches = DocumentStore(store).list_story_engine_batches()
    paths = {item["path"] for item in batches[0]["manifest"]["files"]}
    assert paths == {path, "自定义资料.md"}


def test_review_commit_records_and_replays_changeset_receipt(tmp_path):
    store = _store(tmp_path)
    target = store.create_entity(kind="character", name="甲")
    position = store.create_position(label="渡口", ordinal=1)
    chapter = ChapterDocumentAdapter(store.vault_root, store).create(
        note_path="chapters/opening.md",
        title="开场",
        content="甲来到渡口。",
        status="drafting",
        contract={"objective": "确认渡口线索"},
    )
    request = _request(
        _action(
            "disclosure",
            "record_disclosure",
            record_type="entity",
            record_id=target["id"],
            audience="reader",
            position_id=position["id"],
        )
    )
    staged = _stage(store, request)
    review = ReviewService(store, notes_root=store.vault_root)
    audit = review.create_audit(
        chapter_id=chapter["id"],
        chapter_revision_id=chapter["current_revision_id"],
        run_rules=True,
    )

    committed = review.commit(
        audit_id=audit["id"],
        message="登记读者披露",
        idempotency_key="review-changeset-1",
        selected_proposal_ids=[staged["proposal_id"]],
    )
    receipt = get_operation(store, f"story_changeset:{staged['proposal_id']}")
    assert receipt is not None and receipt["status"] == "completed"
    assert receipt["result"]["commit_id"] == committed["commit"]["id"]

    replayed = review.commit(
        audit_id=audit["id"],
        message="登记读者披露",
        idempotency_key="review-changeset-1",
        selected_proposal_ids=[staged["proposal_id"]],
    )
    assert replayed["replayed"] is True
    assert replayed["commit"]["id"] == committed["commit"]["id"]
    assert len(store.list_disclosures(record_type="entity", record_id=target["id"], audience="reader")) == 1
