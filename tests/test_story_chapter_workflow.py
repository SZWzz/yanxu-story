"""章成果投影：同章跨会话可见、失败与旧成功并存、有界分页、只读（B08）。"""

from __future__ import annotations

import hashlib
import json

import pytest

from backend.story_blueprint_rules import BlueprintCursorStale
from backend.story_chapter_workflow import BUDGET_BYTES, ChapterWorkflowNotFound, ChapterWorkflowService
from backend.agent_store import AgentStore
from backend.story_state import StoryStateStore

NOW = "2026-10-04T00:00:{second:02d}Z"


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    # Agent 表是懒建的：投影要能读它们的行，所以测试里先把表建出来（用真正的 owner）。
    AgentStore(store)
    (tmp_path / "章节").mkdir(exist_ok=True)
    chapter_file = tmp_path / "章节" / "1.md"
    chapter_file.write_text("章节正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    return store, chapter, chapter_file


def _run(store, chapter_id: str, run_id: str, *, kind: str = "outline", status: str = "succeeded",
         updated_at: str = "2026-10-04T00:00:01Z", base_revision_id: str | None = "rev_1") -> None:
    result = {"base_revision_id": base_revision_id, "title": f"{kind} 结果"}
    if kind == "outline":
        result["outline"] = f"{run_id} 的提纲"
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json,
             error_json, input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, '{}', ?, ?, 'fp', 'ctx', ?, ?, ?)
            """,
            (
                run_id, store.project_id, chapter_id, kind, f"key-{run_id}",
                json.dumps(result),
                json.dumps({"code": "provider_unavailable"}) if status in ("failed", "canceled") else None,
                status, updated_at, updated_at,
            ),
        )


def _candidate(store, chapter_id: str, candidate_id: str, *, run_id: str, status: str = "staged",
               updated_at: str = "2026-10-04T00:00:02Z", base_revision_id: str = "rev_1") -> None:
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO draft_candidates
            (id, project_id, chapter_id, narrative_run_id, base_revision_id, title, content,
             risks_json, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?)
            """,
            (candidate_id, store.project_id, chapter_id, run_id, base_revision_id,
             f"候选 {candidate_id}", "候选正文", status, updated_at, updated_at),
        )


def _artifact(store, chapter_id: str, artifact_id: str, *, session_id: str = "s1", kind: str = "outline",
              status: str = "staged", updated_at: str = "2026-10-04T00:00:03Z",
              base_fingerprint: str = "rev_1") -> None:
    turn_id = f"turn-{artifact_id}"
    with AgentStore(store)._connect() as connection:
        # artifact 有指向 turn/session 的外键：先按真实 schema 建最小会话与回合。
        connection.execute(
            "INSERT OR IGNORE INTO agent_v2_sessions "
            "(id, project_id, agent_id, chapter_id, context_json, title, authorization_mode, "
            " message_history_json, created_at, updated_at) "
            "VALUES (?, ?, 'novelist', ?, '{}', '会话', 'ask', '[]', ?, ?)",
            (session_id, store.project_id, chapter_id, updated_at, updated_at),
        )
        connection.execute(
            "INSERT OR IGNORE INTO agent_v2_turns "
            "(id, session_id, project_id, request_id, prompt, chapter_id, context_json, provider, model, "
            " reasoning_effort, status, assistant_text, message_history_json, pending_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, '', ?, '{}', '', '', 'none', 'succeeded', '', '[]', '', ?, ?)",
            (turn_id, session_id, store.project_id, f"req-{artifact_id}", chapter_id, updated_at, updated_at),
        )
        connection.execute(
            """
            INSERT INTO agent_v2_artifacts
            (artifact_id, project_id, session_id, turn_id, attempt_id, kind, title, artifact_version,
             target_chapter_id, base_fingerprint, content_text, content_sha256, content_chars,
             status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (artifact_id, store.project_id, session_id, turn_id, f"attempt-{artifact_id}",
             kind, f"成果 {artifact_id}", chapter_id, base_fingerprint, "成果正文",
             hashlib.sha256("成果正文".encode("utf-8")).hexdigest(), 4, status, updated_at, updated_at),
        )


def _snapshot(store, chapter_file):
    digest = hashlib.sha256(store.db_path.read_bytes()).hexdigest()
    return {"db": digest, "markdown": chapter_file.read_bytes()}


def test_collects_one_chapter_across_sessions_and_owners(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _run(store, chapter["id"], "run_direction", kind="direction")
    _run(store, chapter["id"], "run_outline", kind="outline")
    _candidate(store, chapter["id"], "cand_1", run_id="run_review")
    _artifact(store, chapter["id"], "art_1", session_id="s2")

    page = ChapterWorkflowService(store).page(chapter["id"])

    locator_kinds = {item["locator"]["kind"] for item in page["items"]}
    assert locator_kinds == {"narrative_run", "draft_candidate", "agent_artifact"}
    assert {item["kind"] for item in page["items"]} == {"direction", "outline", "revision"}
    # 另一个会话的成果同样可见，但身份仍属于它自己的 locator。
    artifact = next(item for item in page["items"] if item["locator"]["kind"] == "agent_artifact")
    assert artifact["locator"]["session_id"] == "s2"


def test_latest_failed_attempt_is_separate_and_does_not_hide_an_older_success(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _run(store, chapter["id"], "run_ok", status="succeeded", updated_at="2026-10-04T00:00:01Z")
    _run(store, chapter["id"], "run_bad", status="failed", updated_at="2026-10-04T00:00:09Z")

    page = ChapterWorkflowService(store).page(chapter["id"])

    assert page["latest_attempt"]["status"] == "failed"
    assert page["latest_attempt"]["locator"]["run_id"] == "run_bad"
    assert page["latest_attempt"]["error_code"] == "provider_unavailable"
    assert any(item["status"] == "succeeded" for item in page["items"])


def test_paging_covers_52_items_without_repeats_and_stays_inside_the_budget(tmp_path):
    store, chapter, _file = _env(tmp_path)
    for index in range(52):
        _run(store, chapter["id"], f"run_{index:03d}", updated_at=f"2026-10-04T00:{index // 60:02d}:{index % 60:02d}Z")

    service = ChapterWorkflowService(store)
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        page = service.page(chapter["id"], limit=20, cursor=cursor)
        blob = json.dumps(page, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        assert len(blob.encode("utf-8")) <= BUDGET_BYTES
        assert len(page["items"]) <= 20
        # 投影里没有正文：只有 id/hash/status/locator。
        assert all("content" not in item for item in page["items"])
        seen.extend(item["key"] for item in page["items"])
        pages += 1
        cursor = page["next_cursor"]
        if not cursor:
            break

    assert pages == 3
    assert len(seen) == 52
    assert len(set(seen)) == 52


def test_unknown_ownership_is_not_merged_and_invisible_chapters_stay_invisible(tmp_path):
    store, chapter, _file = _env(tmp_path)
    other = store.create_chapter(note_path="章节/2.md", title="第二章")
    _run(store, chapter["id"], "run_setting", kind="setting")
    _artifact(store, chapter["id"], "art_unknown", kind="something_else")
    _run(store, other["id"], "run_other_chapter")

    page = ChapterWorkflowService(store).page(chapter["id"])

    assert page["items"] == []
    assert page["latest_attempt"] is None
    with pytest.raises(ChapterWorkflowNotFound):
        ChapterWorkflowService(store).page("chapter_missing")


def test_reads_do_not_change_the_database_or_the_manuscript(tmp_path):
    store, chapter, chapter_file = _env(tmp_path)
    _run(store, chapter["id"], "run_1")
    _candidate(store, chapter["id"], "cand_1", run_id="run_1")
    _artifact(store, chapter["id"], "art_1")
    service = ChapterWorkflowService(store)
    before = _snapshot(store, chapter_file)

    service.page(chapter["id"])
    service.page(chapter["id"], limit=1)

    assert _snapshot(store, chapter_file) == before


def test_the_projection_hands_out_ready_to_use_selection_sources(tmp_path):
    """B10：服务端给出可用的作者来源引用，浏览器不自己算 hash。"""

    from backend.story_documents import content_fingerprint
    from backend.story_workflow_sources import freeze_workflow_source, workflow_result_hash

    store, chapter, _file = _env(tmp_path)
    revision = chapter["current_revision_id"]
    _run(store, chapter["id"], "run_outline", kind="outline", base_revision_id=revision)
    _run(store, chapter["id"], "run_stale", kind="outline", base_revision_id="rev_other")
    _run(store, chapter["id"], "run_failed", kind="outline", status="failed", base_revision_id=revision)
    _run(store, chapter["id"], "run_candidate", kind="outline", base_revision_id=revision)
    _candidate(store, chapter["id"], "cand_ok", run_id="run_candidate", base_revision_id=revision)
    _candidate(store, chapter["id"], "cand_rejected", run_id="run_candidate", status="rejected",
               base_revision_id=revision)

    page = ChapterWorkflowService(store).page(chapter["id"])
    by_key = {item["key"]: item for item in page["items"]}

    outline = by_key["run:run_outline"]["selection_source"]
    assert outline["kind"] == "outline_draft"
    assert outline["run_id"] == "run_outline"
    assert outline["base_revision_id"] == revision
    assert outline["result_hash"] == workflow_result_hash({
        "base_revision_id": revision, "title": "outline 结果", "outline": "run_outline 的提纲",
    })

    candidate = by_key["candidate:cand_ok"]["selection_source"]
    assert candidate["kind"] == "candidate_review"
    assert candidate["candidate_id"] == "cand_ok"
    assert candidate["candidate_hash"] == content_fingerprint("候选正文")

    # 不可用的成果不发出引用：基础正文变了、失败、已拒绝。
    assert by_key["run:run_stale"]["selection_source"] is None
    assert by_key["run:run_failed"]["selection_source"] is None
    assert by_key["candidate:cand_rejected"]["selection_source"] is None

    # 环比：拿投影给出的引用去冻结，必须成功（否则前端就是拿了一份假的引用）。
    frozen_outline = freeze_workflow_source(store, tmp_path, outline)
    assert frozen_outline["source_id"] == "run_outline"
    assert frozen_outline["source_outline"] == "run_outline 的提纲"
    frozen_candidate = freeze_workflow_source(store, tmp_path, candidate)
    assert frozen_candidate["source_body"] == "候选正文"
    # 投影里没有正文：只有 hash 与 locator。
    assert all("content" not in item for item in page["items"])


def test_a_provider_outline_uses_its_frozen_input_revision_and_output_envelope(tmp_path):
    """Real worker results bind freshness to the stored input and expose nested output."""

    from backend.story_workflow_sources import freeze_workflow_source, workflow_result_hash

    store, chapter, _file = _env(tmp_path)
    revision = chapter["current_revision_id"]
    provider_result = {
        "task": "outline",
        "provider": "stub",
        "model": "test-model",
        "output": {"outline": "实际 Provider O1"},
        "text": "",
        "input_fingerprint": "input-fingerprint",
        "usage": None,
    }
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json,
             error_json, input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, 'outline', ?, ?, ?, NULL, 'fp', 'ctx', 'succeeded', ?, ?)
            """,
            (
                "run_provider_outline",
                store.project_id,
                chapter["id"],
                "key-provider-outline",
                json.dumps({"chapter_revision_id": revision}),
                json.dumps(provider_result),
                NOW.format(second=1),
                NOW.format(second=1),
            ),
        )

    page = ChapterWorkflowService(store).page(chapter["id"])
    item = next(row for row in page["items"] if row["key"] == "run:run_provider_outline")

    assert item["base_revision_id"] == revision
    assert item["freshness"]["state"] == "fresh"
    source = item["selection_source"]
    assert source["result_hash"] == workflow_result_hash(provider_result)
    frozen = freeze_workflow_source(store, tmp_path, source)
    assert frozen["source_outline"] == "实际 Provider O1"


def test_cursor_is_refused_when_the_projection_moved(tmp_path):
    store, chapter, _file = _env(tmp_path)
    for index in range(3):
        _run(store, chapter["id"], f"run_{index}", updated_at=f"2026-10-04T00:00:0{index}Z")
    service = ChapterWorkflowService(store)
    first = service.page(chapter["id"], limit=1)
    assert first["next_cursor"]

    # 新的成果落进这一章：旧游标必须显式失效，而不是拼两页。
    _run(store, chapter["id"], "run_new", updated_at="2026-10-04T00:00:09Z")
    with pytest.raises(BlueprintCursorStale):
        service.page(chapter["id"], limit=1, cursor=first["next_cursor"])


def test_another_project_cannot_read_this_chapters_work(tmp_path):
    store, chapter, _file = _env(tmp_path)
    _run(store, chapter["id"], "run_1")
    beta = StoryStateStore(tmp_path, project_id="beta")
    AgentStore(beta)

    with pytest.raises(ChapterWorkflowNotFound):
        ChapterWorkflowService(beta).page(chapter["id"])

def test_a_review_item_says_what_it_reviewed(tmp_path):
    """B11：审稿成果也要说清来源——候选就是候选，旧报告归一为已保存章体。"""

    store, chapter, _file = _env(tmp_path)
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, 'review', ?, ?, '{}', NULL, 'fp', 'ctx', 'succeeded', ?, ?)
            """,
            (
                "run_review_candidate", store.project_id, chapter["id"], "key-review-1",
                json.dumps({
                    "review_source": {
                        "source_kind": "candidate_review", "source_id": "cand_1",
                        "source_hash": "a" * 64, "base_body_hash": "b" * 64,
                        "base_revision_id": chapter["current_revision_id"],
                    },
                }),
                "2026-10-04T00:00:01Z", "2026-10-04T00:00:01Z",
            ),
        )
    _run(store, chapter["id"], "run_review_legacy", kind="review")

    page = ChapterWorkflowService(store).page(chapter["id"])
    by_key = {item["key"]: item for item in page["items"]}

    candidate_item = by_key["run:run_review_candidate"]
    assert candidate_item["source_kind"] == "candidate_review"
    assert candidate_item["source_id"] == "cand_1"
    assert candidate_item["source_hash"] == "a" * 64
    # 审稿成果不是「可起草来源」：它没有 selection_source。
    assert candidate_item["selection_source"] is None

    legacy_item = by_key["run:run_review_legacy"]
    assert legacy_item["source_kind"] == "chapter_body"
    assert legacy_item["source_id"] is None
    assert legacy_item["source_hash"] is None


def test_workflow_handoff_uses_visible_directory_order_and_stops_at_last(tmp_path):
    store, first, _ = _env(tmp_path)
    store.create_chapter(note_path="章节/2.md", title="存档", status="archived")
    last = store.create_chapter(note_path="章节/3.md", title="渡口")
    service = ChapterWorkflowService(store)
    page = service.page(first["id"], limit=1)
    assert page["next_chapter"] == {"id": last["id"], "title": "渡口"}
    assert service.page(last["id"])["next_chapter"] is None
