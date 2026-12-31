"""从服务端成果转提案：先冻结目标、按来源读取、只接受协议里明确的字段（B09）。"""

from __future__ import annotations

import json

import pytest

from backend.story_blueprint_service import (
    BlueprintConflict,
    BlueprintNotFound,
    BlueprintService,
    BlueprintValidationError,
)
from backend.story_state import StoryStateStore
from backend.story_workflow_sources import workflow_result_hash

CHAPTER_CONTENT = {
    "kind": "chapter",
    "title": "第一章",
    "purpose": "让主角第一次看见灯塔",
    "goals": [{"id": "goal-1", "text": "灯塔必须出现"}],
    "direction": "由远及近",
    "outline": [{"id": "beat-1", "text": "雾里先听见钟声"}],
    "conflict_and_emotion": "期待与不安",
    "author_notes": "保持短句",
    "references": [],
    "thread_plans": [],
}


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    (tmp_path / "章节").mkdir(exist_ok=True)
    chapter_path = tmp_path / "章节" / "1.md"
    chapter_path.write_text("章节正文原样。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter['id']}"
    current = service.current(scope_key)
    draft = service.save_draft(
        scope_key=scope_key,
        content=CHAPTER_CONTENT,
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_seed_save",
    )
    service.adopt(
        draft_id=draft["draft_id"],
        expected_draft_revision=draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_seed_adopt",
    )
    return store, service, scope_key, chapter


def _target(service, scope_key: str) -> dict:
    current = service.current(scope_key)
    return {
        "scope_key": scope_key,
        "current_content_hash": current["content_hash"],
        "adopted_revision_id": current["adopted_revision_id"],
        "book_revision_id": current["target_ref"]["book_revision_id"],
    }


def _run(store, chapter_id: str, run_id: str, *, kind: str, result: dict, status: str = "succeeded") -> None:
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, '{}', ?, NULL, 'fp', 'ctx', ?, ?, ?)
            """,
            (
                run_id,
                store.project_id,
                chapter_id,
                kind,
                f"key-{run_id}",
                json.dumps(result, ensure_ascii=False),
                status,
                "2026-10-04T00:00:01Z",
                "2026-10-04T00:00:01Z",
            ),
        )


def _draft_ids(service, scope_key: str) -> list[str]:
    return [item["id"] for item in service.drafts(scope_key)["items"]]


def test_a_succeeded_direction_run_becomes_a_proposal_with_the_other_fields_kept(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    before = service.current(scope_key)
    contract_before = store.get_chapter(chapter["id"])["contract"]
    result = {"direction": "她先去找守灯人。"}
    _run(store, chapter["id"], "run_dir_1", kind="direction", result=result)

    answer = service.proposal_from_source(
        target_ref=_target(service, scope_key),
        source_kind="direction_result",
        source_id="run_dir_1",
        source_hash=workflow_result_hash(result),
        operation_id="op_from_direction",
    )

    proposal = service.draft(answer["proposal"]["id"])
    assert proposal["status"] == "proposed"
    assert proposal["content"]["direction"] == "她先去找守灯人。"
    # 其他当前字段原样保留（不是拿成果整份顶掉规划）。
    assert proposal["content"]["goals"] == CHAPTER_CONTENT["goals"]
    assert proposal["content"]["author_notes"] == CHAPTER_CONTENT["author_notes"]
    assert proposal["content"]["outline"] == CHAPTER_CONTENT["outline"]
    # 转换只产出一份提案：current、章约束、正文都没动。
    assert service.current(scope_key)["content_hash"] == before["content_hash"]
    assert store.get_chapter(chapter["id"])["contract"] == contract_before
    assert (tmp_path / "章节" / "1.md").read_text(encoding="utf-8") == "章节正文原样。\n"


def test_a_succeeded_outline_run_maps_its_lines_to_beats(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    result = {"outline": "雾里先听见钟声\n她数了三下\n灯火才亮"}
    _run(store, chapter["id"], "run_outline_1", kind="outline", result=result)

    answer = service.proposal_from_source(
        target_ref=_target(service, scope_key),
        source_kind="outline_result",
        source_id="run_outline_1",
        source_hash=workflow_result_hash(result),
        operation_id="op_from_outline",
    )

    content = service.draft(answer["proposal"]["id"])["content"]
    assert [beat["text"] for beat in content["outline"]] == ["雾里先听见钟声", "她数了三下", "灯火才亮"]
    assert all(isinstance(beat["id"], str) and beat["id"] for beat in content["outline"])
    assert content["direction"] == CHAPTER_CONTENT["direction"]


def test_a_changed_result_hash_is_stale_instead_of_silently_converted(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    seeded = _draft_ids(service, scope_key)
    _run(store, chapter["id"], "run_dir_2", kind="direction", result={"direction": "新方向"})

    with pytest.raises(BlueprintConflict) as caught:
        service.proposal_from_source(
            target_ref=_target(service, scope_key),
            source_kind="direction_result",
            source_id="run_dir_2",
            source_hash=workflow_result_hash({"direction": "旧方向"}),
            operation_id="op_from_stale",
        )

    assert "stale" in caught.value.code
    # 没有多出任何草稿：拒绝就是拒绝。
    assert _draft_ids(service, scope_key) == seeded


def test_a_source_from_another_chapter_or_a_failed_run_is_unavailable(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    seeded = _draft_ids(service, scope_key)
    other = store.create_chapter(note_path="章节/2.md", title="第二章")
    result = {"direction": "别人的方向"}
    _run(store, other["id"], "run_other", kind="direction", result=result)
    _run(store, chapter["id"], "run_failed", kind="direction", result=result, status="failed")

    for run_id, chapter_id in (("run_other", other["id"]), ("run_failed", chapter["id"])):
        with pytest.raises(BlueprintValidationError) as caught:
            service.proposal_from_source(
                target_ref=_target(service, scope_key),
                source_kind="direction_result",
                source_id=run_id,
                source_hash=workflow_result_hash(result),
                operation_id=f"op_unavailable_{run_id}",
            )
        assert "unavailable" in caught.value.code
        if run_id == "run_failed":
            assert "方向或提纲" in caught.value.message

    assert _draft_ids(service, scope_key) == seeded


def test_a_moved_target_refuses_before_reading_the_source(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    target = _target(service, scope_key)
    _run(store, chapter["id"], "run_dir_3", kind="direction", result={"direction": "新方向"})
    # 目标在冻结之后被别的入口改了：提案必须作废，而不是基于旧规划落一份。
    current = service.current(scope_key)
    moved = service.save_draft(
        scope_key=scope_key,
        content={**CHAPTER_CONTENT, "author_notes": "别人改过"},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_move_target",
    )
    service.adopt(
        draft_id=moved["draft_id"],
        expected_draft_revision=moved["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_move_adopt",
    )

    with pytest.raises(BlueprintConflict) as caught:
        service.proposal_from_source(
            target_ref=target,
            source_kind="direction_result",
            source_id="run_dir_3",
            source_hash=workflow_result_hash({"direction": "新方向"}),
            operation_id="op_moved_target",
        )

    assert "stale" in caught.value.code


def test_a_chapter_proposal_becomes_stale_after_the_adopted_book_blueprint_changes(tmp_path):
    store, service, scope_key, _chapter = _env(tmp_path)

    book = service.current("book")
    book_v1 = service.save_draft(
        scope_key="book",
        content={**book["content"], "premise": "全书前提 V1"},
        base_content_hash=book["content_hash"],
        base_adopted_revision_id=book["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_book_v1_save",
    )
    service.adopt(
        draft_id=book_v1["draft_id"],
        expected_draft_revision=book_v1["revision"],
        expected_current_hash=book["content_hash"],
        expected_adopted_revision_id=book["adopted_revision_id"],
        operation_id="op_book_v1_adopt",
    )

    proposal = service.stage_proposal(
        target_snapshot=_target(service, scope_key),
        content=CHAPTER_CONTENT,
        source={"kind": "test", "id": "run_book_dependency", "hash": "source-hash"},
        operation_id="op_chapter_proposal",
    )["proposal"]

    book_v2_current = service.current("book")
    book_v2 = service.save_draft(
        scope_key="book",
        content={**book_v2_current["content"], "premise": "全书前提 V2"},
        base_content_hash=book_v2_current["content_hash"],
        base_adopted_revision_id=book_v2_current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_book_v2_save",
    )
    service.adopt(
        draft_id=book_v2["draft_id"],
        expected_draft_revision=book_v2["revision"],
        expected_current_hash=book_v2_current["content_hash"],
        expected_adopted_revision_id=book_v2_current["adopted_revision_id"],
        operation_id="op_book_v2_adopt",
    )

    summary = next(item for item in service.drafts(scope_key)["items"] if item["id"] == proposal["id"])
    detail = service.draft(proposal["id"])

    assert summary["freshness"]["state"] == "stale"
    assert detail["freshness"]["state"] == "stale"
    assert "全书" in summary["freshness"]["reason"]


def test_plain_prose_that_is_not_blueprint_content_is_refused_with_a_copy_hint(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    seeded = _draft_ids(service, scope_key)
    reader = lambda artifact_id: {  # noqa: E731 - 夹具：只有普通正文的 Agent 成果
        "artifact_id": artifact_id,
        "target_chapter_id": chapter["id"],
        "content_sha256": "hash_prose",
        "content_text": "她推开了门，风从缝里钻进来。",
        "source_manifest": {"project_id": store.project_id},
    }
    service_with_artifacts = BlueprintService(store, artifact_reader=reader)

    with pytest.raises(BlueprintValidationError) as caught:
        service_with_artifacts.proposal_from_source(
            target_ref=_target(service, scope_key),
            source_kind="artifact",
            source_id="artifact_prose",
            source_hash="hash_prose",
            operation_id="op_prose",
        )

    assert caught.value.code == "blueprint_source_not_convertible"
    assert "手动复制" in caught.value.message
    assert _draft_ids(service, scope_key) == seeded


def test_a_structured_artifact_of_the_same_scope_converts_into_a_whole_proposal(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    converted = {**CHAPTER_CONTENT, "direction": "照着成果那一版"}
    reader = lambda artifact_id: {  # noqa: E731
        "artifact_id": artifact_id,
        "target_chapter_id": chapter["id"],
        "content_sha256": "hash_structured",
        "content_text": "成果正文（转换时不用它，只看 manifest 里的蓝图内容）。",
        "source_manifest": {"project_id": store.project_id, "blueprint_content": converted},
    }
    service_with_artifacts = BlueprintService(store, artifact_reader=reader)

    answer = service_with_artifacts.proposal_from_source(
        target_ref=_target(service, scope_key),
        source_kind="artifact",
        source_id="artifact_structured",
        source_hash="hash_structured",
        operation_id="op_structured",
    )

    content = service.draft(answer["proposal"]["id"])["content"]
    assert content["direction"] == "照着成果那一版"
    assert content["goals"] == CHAPTER_CONTENT["goals"]


def test_an_unknown_artifact_is_not_found_instead_of_invented(tmp_path):
    store, service, scope_key, _chapter = _env(tmp_path)

    with pytest.raises(BlueprintNotFound, match="助手"):
        BlueprintService(store, artifact_reader=lambda _id: None).proposal_from_source(
            target_ref=_target(service, scope_key),
            source_kind="artifact",
            source_id="artifact_missing",
            source_hash="hash_x",
            operation_id="op_missing_artifact",
        )


def test_the_same_operation_converts_exactly_once(tmp_path):
    store, service, scope_key, chapter = _env(tmp_path)
    seeded = _draft_ids(service, scope_key)
    result = {"direction": "只该有一份"}
    _run(store, chapter["id"], "run_dir_4", kind="direction", result=result)
    target = _target(service, scope_key)
    args = {
        "target_ref": target,
        "source_kind": "direction_result",
        "source_id": "run_dir_4",
        "source_hash": workflow_result_hash(result),
        "operation_id": "op_once",
    }

    first = service.proposal_from_source(**args)
    second = service.proposal_from_source(**args)

    assert second == first
    ids = _draft_ids(service, scope_key)
    assert len(ids) == len(seeded) + 1
    assert first["proposal"]["id"] in ids
    assert set(seeded).issubset(set(ids))
    # 同一 operation 换一份内容也不行：指纹不同就拒绝。
    with pytest.raises(BlueprintConflict):
        service.proposal_from_source(**{**args, "source_hash": workflow_result_hash({"direction": "另一份"})})
