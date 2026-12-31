from __future__ import annotations

import pytest

from backend.http.routers import story_records
from backend.story_documents import ChapterDocumentAdapter, content_fingerprint
from backend.story_engine_queries import SCHEMA_VERSION
from backend.story_material_workflows import StoryMaterialWorkflowError, StoryMaterialWorkflowService
from backend.story_review import ReviewError, ReviewService
from backend.story_state import StoryStateStore


def _finish_route(coroutine):
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise AssertionError("route unexpectedly awaited an async dependency")


def _setup(tmp_path, *, body: str = "示例人物在渡口受伤，随后与船夫告别。"):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="alpha")
    notes_root = tmp_path / "notes"
    notes_root.mkdir()
    chapter = ChapterDocumentAdapter(notes_root, store).create(
        note_path="chapters/ferry.md", title="渡口", content=body
    )
    person = store.create_entity(kind="character", name="示例人物", summary="安然无恙")
    before = store.create_position(label="抵达渡口", ordinal=1)
    after = store.create_position(label="与船夫告别", ordinal=2)
    workflows = StoryMaterialWorkflowService(store, notes_root=str(notes_root))
    run = workflows.create("chapter_sync", chapter_id=chapter["id"], position_id=before["id"])
    # Advance the read/extract/time stages using the same CAS interface as the UI.
    for index in range(3):
        batch_id = f"b{index + 1}"
        current = workflows.get(run["id"])
        workflows.update_batch(
            run["id"], batch_id, expected_revision=current["revision"],
            status="active", note="开始本阶段",
        )
        current = workflows.get(run["id"])
        workflows.update_batch(
            run["id"], batch_id, expected_revision=current["revision"],
            status="completed", note="已按冻结范围完成核对",
        )
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b4", expected_revision=current["revision"],
        status="active", note="准备保存章节变化候选",
    )
    first = "示例人物在渡口受伤"
    second = "与船夫告别"
    request = {
        "schema_version": SCHEMA_VERSION,
        "actions": [
            {
                "action_id": "injury",
                "type": "set_material_fields",
                "entity_id": person["id"],
                "core": {"summary": "左臂受伤"},
                "effective_position_id": before["id"],
                "evidence": [{
                    "source": chapter["note_path"], "chapter_id": chapter["id"],
                    "revision_id": chapter["current_revision_id"],
                    "content_hash": content_fingerprint(body),
                    "locator": "chapter excerpt", "quote": first,
                    "start": body.index(first), "end": body.index(first) + len(first),
                }],
            },
            {
                "action_id": "departure",
                "type": "record_event",
                "title": "告别船夫",
                "position_id": after["id"],
                "occurrence": "occurred",
                "evidence": [{
                    "source": chapter["note_path"], "chapter_id": chapter["id"],
                    "revision_id": chapter["current_revision_id"],
                    "content_hash": content_fingerprint(body),
                    "locator": "chapter excerpt", "quote": second,
                    "start": body.index(second), "end": body.index(second) + len(second),
                }],
            },
        ],
    }
    return store, notes_root, chapter, person, before, after, workflows, run, request


def test_full_audit_uses_the_names_in_the_material_library(tmp_path):
    *_, workflows, _run, _request = _setup(tmp_path)
    inventory = workflows.create("full_audit")
    item = next(
        item for batch in inventory["batches"] if batch["item_count"]
        for item in workflows.get_batch(inventory["id"], batch["id"])["items"]
        if item["record_type"] == "entities"
    )
    assert item["label"] == "人物 · 示例人物"
    assert inventory["title"] == "核对全书资料"
    categories = {batch["category"] for batch in inventory["batches"]}
    assert {"资料条目与扩展属性", "资料档案", "资料图片", "信息揭晓时间"} <= categories


def test_author_can_tell_what_will_be_checked_and_when_changes_take_effect(tmp_path):
    *_, workflows, run, _request = _setup(tmp_path)
    assert run["title"] == "章节资料同步 · 渡口"
    stage = workflows.get_batch(run["id"], "b4")
    assert stage["label"] == "暂存修改建议，等待确认"
    assert "采用后" in stage["instructions"] and "单独" in stage["instructions"]
    verify = workflows.get_batch(run["id"], "b5")
    assert verify["label"] == "核对保存结果"
    assert "尚未处理" in verify["instructions"]
    for batch in (stage, verify):
        assert not any(term in batch["instructions"] for term in ("回读", "Story Commit", "写入", "正典"))


def test_chapter_sync_stages_one_bound_candidate_and_preserves_explicit_positions(tmp_path):
    store, notes_root, chapter, person, before, after, workflows, run, request = _setup(tmp_path)

    staged = workflows.stage_changeset(
        run["id"], "b4", request, actor="author:test-session", session_id="session-1"
    )
    replayed = workflows.stage_changeset(
        run["id"], "b4", request, actor="author:test-session", session_id="session-1"
    )

    assert staged["proposal_id"] == replayed["proposal_id"]
    assert workflows.get_batch(run["id"], "b4")["note"] == "已暂存 1 项修改建议，请决定是否采用。"
    proposal = store.get_proposal(staged["proposal_id"])
    assert proposal["status"] == "pending"
    assert proposal["payload"]["chapter_source"] == {
        "chapter_id": chapter["id"],
        "revision_id": chapter["current_revision_id"],
        "content_hash": content_fingerprint((notes_root / chapter["note_path"]).read_text(encoding="utf-8")),
    }
    assert proposal["payload"]["intent_category"] == "chapter_analysis"
    assert [action.get("effective_position_id", action.get("position_id")) for action in proposal["payload"]["actions"]] == [
        before["id"], after["id"],
    ]
    assert workflows.get_batch(run["id"], "b4")["candidate_proposal_ids"] == [staged["proposal_id"]]
    assert store.get_entity(person["id"])["summary"] == "安然无恙"

    committed = ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="采用章节资料候选", author="author:test-session"
    )
    assert committed["proposal"]["status"] == "committed"
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b4", expected_revision=current["revision"],
        status="completed", note="候选已采用并关联到 Story Commit",
    )
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b5", expected_revision=current["revision"],
        status="active", note="开始回读核验",
    )
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b5", expected_revision=current["revision"],
        status="completed", note="已核对实际资料与时点记录",
    )
    readback = workflows.get_batch(run["id"], "b5")["readback"]
    assert readback["status"] == "verified"
    assert readback["action_count"] == 2
    assert store.get_entity(person["id"])["summary"] == "左臂受伤"


def test_chapter_sync_refuses_changed_frozen_source_without_staging(tmp_path):
    store, notes_root, chapter, _person, _before, _after, workflows, run, request = _setup(tmp_path)
    path = notes_root / chapter["note_path"]
    path.write_text("正文已由作者改动。", encoding="utf-8", newline="")

    with pytest.raises(StoryMaterialWorkflowError) as exc:
        workflows.stage_changeset(
            run["id"], "b4", request, actor="author:test-session", session_id="session-1"
        )

    assert exc.value.code == "chapter_source_stale"
    assert store.list_proposals() == []
    assert workflows.get_batch(run["id"], "b4")["candidate_proposal_ids"] == []


def test_staged_chapter_candidate_expires_if_body_changes_before_author_adoption(tmp_path):
    store, notes_root, chapter, person, _before, _after, workflows, run, request = _setup(tmp_path)
    staged = workflows.stage_changeset(
        run["id"], "b4", request, actor="author:test-session", session_id="session-1"
    )
    (notes_root / chapter["note_path"]).write_text("作者改动了当前章节。", encoding="utf-8", newline="")

    with pytest.raises(ReviewError, match="validation_expired"):
        ReviewService(store, notes_root=notes_root).commit_agent_proposal(
            proposal_id=staged["proposal_id"], message="不应采用旧证据", author="author:test-session"
        )

    assert store.get_proposal(staged["proposal_id"])["status"] == "pending"
    assert store.get_entity(person["id"])["summary"] == "安然无恙"
    assert store.list_events() == []


def test_chapter_sync_cannot_complete_stage_or_verify_before_commit_and_readback(tmp_path):
    _store, _notes_root, _chapter, _person, _before, _after, workflows, run, _request = _setup(tmp_path)
    current = workflows.get(run["id"])

    with pytest.raises(StoryMaterialWorkflowError) as exc:
        workflows.update_batch(
            run["id"], "b4", expected_revision=current["revision"],
            status="completed", note="候选已生成",
        )
    assert exc.value.code == "workflow_candidate_uncommitted"
    assert "确认本章无变化" in exc.value.message

    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b4", expected_revision=current["revision"],
        status="awaiting_author", note="有待作者采用的候选",
    )
    current = workflows.get(run["id"])
    with pytest.raises(StoryMaterialWorkflowError) as exc:
        workflows.update_batch(
            run["id"], "b5", expected_revision=current["revision"],
            status="active", note="开始核验",
        )
    assert exc.value.code == "workflow_author_decision_pending"


def test_author_can_confirm_no_changes_without_fabricating_a_candidate(tmp_path):
    store, _notes_root, _chapter, _person, _before, _after, workflows, run, _request = _setup(tmp_path)
    current = workflows.get(run["id"])

    with pytest.raises(StoryMaterialWorkflowError) as exc:
        workflows.update_batch(
            run["id"], "b4", expected_revision=current["revision"],
            status="completed", note="本章没有变化",
        )
    assert exc.value.code == "workflow_candidate_uncommitted"

    current = workflows.get(run["id"])
    result = workflows.update_batch(
        run["id"], "b4", expected_revision=current["revision"],
        status="completed", note="作者确认没有可安全补录的变化。",
        author_confirmed_no_changes=True,
    )
    stage = workflows.get_batch(run["id"], "b4")
    assert stage["status"] == "completed"
    assert stage["author_confirmed_no_changes"] is True
    assert store.list_events() == []

    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b5", expected_revision=current["revision"],
        status="active", note="开始回读核验",
    )
    current = workflows.get(run["id"])
    verified = workflows.update_batch(
        run["id"], "b5", expected_revision=current["revision"],
        status="completed", note="确认没有需回读的正典变化。",
    )
    readback = workflows.get_batch(run["id"], "b5")["readback"]
    assert readback == {
        "status": "verified", "proposal_count": 0, "action_count": 0, "commit_ids": [],
    }


def test_no_change_confirmation_is_rejected_when_a_candidate_exists(tmp_path):
    _store, _notes_root, _chapter, _person, _before, _after, workflows, run, request = _setup(tmp_path)
    staged = workflows.stage_changeset(
        run["id"], "b4", request, actor="author", session_id="session-a",
    )
    current = workflows.get(run["id"])

    with pytest.raises(StoryMaterialWorkflowError) as exc:
        workflows.update_batch(
            run["id"], "b4", expected_revision=current["revision"],
            status="completed", note="作者确认没有变化。",
            author_confirmed_no_changes=True,
        )
    assert exc.value.code == "workflow_no_change_conflict"
    assert workflows.get_batch(run["id"], "b4")["candidate_proposal_ids"] == [staged["proposal_id"]]


def test_rejected_candidate_is_a_resolved_author_decision_without_canon_write(tmp_path):
    store, _notes_root, _chapter, person, _before, _after, workflows, run, request = _setup(tmp_path)
    staged = workflows.stage_changeset(
        run["id"], "b4", request, actor="author:test-session", session_id="session-reject"
    )
    store.set_proposal_status(staged["proposal_id"], "rejected")

    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b4", expected_revision=current["revision"],
        status="completed", note="作者已拒绝本项候选，未写入正典。",
    )
    assert store.get_entity(person["id"])["summary"] == "安然无恙"
    assert store.list_commits() == []

    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b5", expected_revision=current["revision"],
        status="active", note="开始核对作者拒绝的候选未写入正典",
    )
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b5", expected_revision=current["revision"],
        status="completed", note="已核实被拒绝候选未产生正典变化。",
    )

    assert workflows.get_batch(run["id"], "b5")["readback"] == {
        "status": "verified", "proposal_count": 1, "action_count": 0, "commit_ids": [],
    }


def test_repeated_workflow_reuses_an_already_committed_candidate(tmp_path):
    store, notes_root, chapter, _person, _before, _after, workflows, run, request = _setup(tmp_path)
    staged = workflows.stage_changeset(
        run["id"], "b4", request, actor="author:test-session", session_id="session-repeat"
    )
    ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="采用章节资料候选", author="author:test-session"
    )
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b4", expected_revision=current["revision"],
        status="completed", note="候选已采用并关联到 Story Commit",
    )

    repeated = workflows.create("chapter_sync", chapter_id=chapter["id"], position_id=_before["id"])
    for index in range(3):
        current = workflows.get(repeated["id"])
        workflows.update_batch(
            repeated["id"], f"b{index + 1}", expected_revision=current["revision"],
            status="active", note="开始本阶段",
        )
        current = workflows.get(repeated["id"])
        workflows.update_batch(
            repeated["id"], f"b{index + 1}", expected_revision=current["revision"],
            status="completed", note="已按冻结范围完成核对",
        )
    current = workflows.get(repeated["id"])
    workflows.update_batch(
        repeated["id"], "b4", expected_revision=current["revision"],
        status="active", note="准备保存章节变化候选",
    )
    replayed = workflows.stage_changeset(
        repeated["id"], "b4", request, actor="author:test-session", session_id="session-repeat"
    )

    assert replayed["proposal_id"] == staged["proposal_id"]
    assert workflows.get_batch(repeated["id"], "b4")["status"] == "completed"
    assert workflows.get_batch(repeated["id"], "b4")["note"] == "这份建议已采用，已核对修改记录。"
    assert workflows.get_batch(repeated["id"], "b4")["candidate_proposal_ids"] == [staged["proposal_id"]]


def test_chapter_sync_does_not_mark_readback_complete_when_committed_data_moved(tmp_path):
    store, notes_root, _chapter, person, _before, _after, workflows, run, request = _setup(tmp_path)
    staged = workflows.stage_changeset(
        run["id"], "b4", request, actor="author:test-session", session_id="session-1"
    )
    ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=staged["proposal_id"], message="采用章节候选", author="author:test-session"
    )
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b4", expected_revision=current["revision"],
        status="completed", note="已采用",
    )
    current = workflows.get(run["id"])
    workflows.update_batch(
        run["id"], "b5", expected_revision=current["revision"],
        status="active", note="开始回读",
    )
    current = store.get_entity(person["id"])
    store.update_entity(
        person["id"], expected_revision_id=current["revision_id"], summary="后续作者修订"
    )
    revision = workflows.get(run["id"])["revision"]

    with pytest.raises(StoryMaterialWorkflowError) as exc:
        workflows.update_batch(
            run["id"], "b5", expected_revision=revision,
            status="completed", note="标记完成",
        )

    assert exc.value.code == "workflow_readback_mismatch"
    assert workflows.get_batch(run["id"], "b5")["status"] == "active"


def test_story_changeset_workflow_arguments_are_a_strict_pair():
    from pydantic import ValidationError

    from backend.agent_tool_schemas import StageStoryChangesetArgs

    with pytest.raises(ValidationError, match="must be supplied together"):
        StageStoryChangesetArgs.model_validate({
            "actions": [{"action_id": "a", "type": "record_event"}],
            "workflow_run_id": "run-1",
        })


def test_http_staging_attaches_candidate_to_the_chapter_sync_batch(tmp_path, monkeypatch):
    store, notes_root, _chapter, _person, _before, _after, workflows, run, request = _setup(tmp_path)
    monkeypatch.setattr(story_records, "get_story_store", lambda project_id=None: store)
    monkeypatch.setattr(
        story_records,
        "get_project_notes_dir",
        lambda project_id=None, create=False: str(notes_root),
    )

    result = _finish_route(story_records.stage_story_changeset(
        {
            "actions": request["actions"],
            "workflow_run_id": run["id"],
            "workflow_batch_id": "b4",
        },
        project_id="alpha",
        idempotency_key="chapter-sync-http",
    ))

    proposal = store.get_proposal(result["proposal_id"])
    assert result["message"] == "已暂存本章的修改建议。请先审阅，采用后才会更新设定。"
    assert proposal["payload"]["scope"]["session_id"] == "http:chapter-sync-http"
    assert workflows.get_batch(run["id"], "b4")["candidate_proposal_ids"] == [result["proposal_id"]]

    ReviewService(store, notes_root=notes_root).commit_agent_proposal(
        proposal_id=result["proposal_id"], message="采用本章修改建议", author="author"
    )
    replayed = _finish_route(story_records.stage_story_changeset(
        {
            "actions": request["actions"],
            "workflow_run_id": run["id"],
            "workflow_batch_id": "b4",
        },
        project_id="alpha",
        idempotency_key="chapter-sync-http",
    ))
    assert replayed["status"] == "committed"
    assert replayed["message"] == "这份建议已采用，已核对修改记录。"
