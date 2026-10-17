"""长任务业务映射（HA05 第 3 层）：章节草稿的业务游标与产生它的那一跑是同一件事。

这一层要证三件事：

1. 每一步都记着**出处**（turn/attempt/operation），业务进度与 run 进度对得上；
2. 只有一个游标：只能接着下一段写，跳着写被明确拒绝（不是静默覆盖）；
3. 进度视图把「缺口」与「缺少出处」显式报出来，而不是假装一切正常。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.agent_chapter_drafts import (
    bind_writing_task,
    chapter_draft_progress,
    continue_chapter_draft,
    finalize_chapter_draft,
    stage_chapter_draft_segment,
)
from backend.agent_store import AgentStore
from backend.story_state import StoryStateError, StoryStateStore


def _store(tmp_path: Path) -> tuple[StoryStateStore, AgentStore, str]:
    story = StoryStateStore(tmp_path, project_id="alpha")
    journal = AgentStore(story)
    session = journal.create_session()
    return story, journal, session["id"]


def _stage(journal: AgentStore, session_id: str, index: int, text: str, *, turn: str = "turn-1", attempt: str = "attempt-1"):
    return stage_chapter_draft_segment(
        journal,
        project_id="alpha",
        session_id=session_id,
        draft_id="draft-long-1",
        chapter_id="chapter-1",
        segment_index=index,
        content=text,
        current_revision_id="revision-1",
        base_content_fingerprint="fingerprint-1",
        turn_id=turn,
        attempt_id=attempt,
        operation_id=f"op-{index}",
    )


def test_every_segment_records_which_run_produced_it(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    _stage(journal, session_id, 1, "第一段。", turn="turn-a", attempt="attempt-a")
    _stage(journal, session_id, 2, "第二段。", turn="turn-b", attempt="attempt-b")

    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert [step["segment_index"] for step in progress["steps"]] == [1, 2]
    assert [step["turn_id"] for step in progress["steps"]] == ["turn-a", "turn-b"]
    assert [step["attempt_id"] for step in progress["steps"]] == ["attempt-a", "attempt-b"]
    assert [step["operation_id"] for step in progress["steps"]] == ["op-1", "op-2"]
    assert progress["provenance_missing"] is False


def test_only_one_cursor_so_a_gap_is_refused(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    _stage(journal, session_id, 1, "第一段。")
    with pytest.raises(StoryStateError, match="chapter_draft_segment_out_of_order"):
        _stage(journal, session_id, 3, "第三段。")

    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert progress["staged_segments"] == 1
    assert progress["next_segment_index"] == 2, "下一段必须还是 2 —— 跳写没有推进游标"
    assert progress["contiguous"] is True and progress["gaps"] == []


def test_the_next_index_tracks_the_staged_segments(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    for index in (1, 2, 3):
        _stage(journal, session_id, index, f"第{index}段。")
    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert progress["next_segment_index"] == 4
    assert progress["staged_segments"] == 3
    assert progress["status"] == "building"

    finalized = finalize_chapter_draft(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1", expected_segment_count=3
    )
    assert finalized["status"] == "ready"
    after = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert after["status"] == "ready"
    assert after["content_sha256"] == finalized["content_sha256"]


def test_a_segment_without_provenance_is_reported_not_hidden(tmp_path):
    """迁移前写的段没有出处：进度如实标 `provenance_missing`，而不是假装它来自某一跑。"""

    _story, journal, session_id = _store(tmp_path)
    _stage(journal, session_id, 1, "第一段。", turn="", attempt="")
    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert progress["provenance_missing"] is True
    assert progress["steps"][0]["turn_id"] == ""


def test_idempotent_retry_does_not_require_provenance_to_match(tmp_path):
    """同一段的幂等重试（另一个 turn 又来一次）不算冲突：段是不可变的，出处保留第一次的。"""

    _story, journal, session_id = _store(tmp_path)
    _stage(journal, session_id, 1, "第一段。", turn="turn-a")
    again = _stage(journal, session_id, 1, "第一段。", turn="turn-b")
    assert again["idempotent_retry"] is True
    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert progress["steps"][0]["turn_id"] == "turn-a"
    assert progress["staged_segments"] == 1


# --- 归属任务（作者 2026-10-17 决定） -----------------------------------------


def _draft_with_task(journal: AgentStore, session_id: str, task: str, *, index: int = 1, text: str = "第一段。"):
    return stage_chapter_draft_segment(
        journal,
        project_id="alpha",
        session_id=session_id,
        draft_id="draft-task-1",
        chapter_id="chapter-1",
        segment_index=index,
        content=text,
        current_revision_id="revision-1",
        base_content_fingerprint="fingerprint-1",
        turn_id="turn-1",
        attempt_id="attempt-1",
        writing_task_id=task,
    )


def test_a_draft_belongs_to_one_writing_task_and_keeps_its_source_session(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    _draft_with_task(journal, session_id, "task-alpha")
    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-task-1"
    )
    assert progress["writing_task_id"] == "task-alpha"
    assert progress["task_mapping"] == {"status": "mapped", "writing_task_id": "task-alpha"}
    assert progress["created_session_id"] == session_id, "session 只记来源，不是归属"
    assert progress["draft_version"] == 1


def test_a_second_writing_task_cannot_take_the_same_draft(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    _draft_with_task(journal, session_id, "task-alpha")
    with pytest.raises(StoryStateError, match="chapter_draft_task_conflict"):
        _draft_with_task(journal, session_id, "task-beta", index=2, text="第二段。")


def test_a_new_session_cannot_take_over_a_task_draft_without_naming_the_task(tmp_path):
    story, journal, session_id = _store(tmp_path)
    other = journal.create_session()["id"]
    _draft_with_task(journal, session_id, "task-alpha")

    # 普通新会话（没带任务）→ 明确拒绝，不能自动接管/合并。
    with pytest.raises(StoryStateError, match="chapter_draft_task_required"):
        stage_chapter_draft_segment(
            journal,
            project_id="alpha",
            session_id=other,
            draft_id="draft-task-1",
            chapter_id="chapter-1",
            segment_index=2,
            content="第二段。",
            current_revision_id="revision-1",
            base_content_fingerprint="fingerprint-1",
            turn_id="turn-2",
            attempt_id="attempt-2",
            allow_cross_session=True,
        )
    # 显式带上同一个写作任务 + 允许跨会话 → 接续成功，且记下新的来源会话。
    _story2, journal2, _ = story, journal, None
    turn = journal.create_turn(other, request_id="cross-session", prompt="继续写")
    stage_chapter_draft_segment(
        journal,
        project_id="alpha",
        session_id=other,
        draft_id="draft-task-1",
        chapter_id="chapter-1",
        segment_index=2,
        content="第二段。",
        current_revision_id="revision-1",
        base_content_fingerprint="fingerprint-1",
        turn_id=turn["id"],
        attempt_id="attempt-cross",
        writing_task_id="task-alpha",
        allow_cross_session=True,
    )
    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=other, draft_id="draft-task-1"
    )
    assert progress["staged_segments"] == 2
    assert progress["created_session_id"] == session_id
    assert progress["last_writer_session_id"] == other, "来源会话要跟着最近一次写入更新"


def test_a_stale_draft_version_is_a_named_conflict_not_an_overwrite(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    _draft_with_task(journal, session_id, "task-alpha")  # 版本 1
    with pytest.raises(StoryStateError, match="chapter_draft_version_conflict"):
        stage_chapter_draft_segment(
            journal,
            project_id="alpha",
            session_id=session_id,
            draft_id="draft-task-1",
            chapter_id="chapter-1",
            segment_index=2,
            content="第二段。",
            current_revision_id="revision-1",
            base_content_fingerprint="fingerprint-1",
            writing_task_id="task-alpha",
            expected_draft_version=0,
        )
    progress = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-task-1"
    )
    assert progress["staged_segments"] == 1, "冲突之后数据一个字都不该变"
    assert progress["draft_version"] == 1


def test_continuing_a_task_is_explicit_and_never_guesses(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    other = journal.create_session()["id"]
    _draft_with_task(journal, session_id, "task-alpha")

    resumed = continue_chapter_draft(
        journal, project_id="alpha", session_id=other, writing_task_id="task-alpha"
    )
    assert resumed["draft_id"] == "draft-task-1"
    assert resumed["next_segment_index"] == 2

    with pytest.raises(StoryStateError, match="chapter_draft_task_not_found"):
        continue_chapter_draft(
            journal, project_id="alpha", session_id=other, writing_task_id="task-that-does-not-exist"
        )


def test_two_drafts_under_one_task_are_an_explicit_ambiguity(tmp_path):
    _story, journal, session_id = _store(tmp_path)
    _draft_with_task(journal, session_id, "task-alpha")
    stage_chapter_draft_segment(
        journal,
        project_id="alpha",
        session_id=session_id,
        draft_id="draft-task-2",
        chapter_id="chapter-2",
        segment_index=1,
        content="另一份草稿。",
        current_revision_id="revision-2",
        base_content_fingerprint="fingerprint-2",
        writing_task_id="task-alpha",
    )
    with pytest.raises(StoryStateError, match="chapter_draft_task_ambiguous"):
        continue_chapter_draft(journal, project_id="alpha", session_id=session_id, writing_task_id="task-alpha")


def test_binding_a_legacy_draft_is_explicit_and_dry_run_writes_nothing(tmp_path):
    """旧草稿只有 session_id：保留原记录；补绑要作者显式指定任务，且先能 dry-run。"""

    _story, journal, session_id = _store(tmp_path)
    _stage(journal, session_id, 1, "旧草稿第一段。")  # 没有写作任务
    before = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert before["task_mapping"]["status"] == "unmapped"

    preview = bind_writing_task(
        journal, project_id="alpha", draft_id="draft-long-1", writing_task_id="task-alpha", dry_run=True
    )
    assert preview["dry_run"] is True and preview["already_bound"] is False
    assert chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )["writing_task_id"] == "", "dry-run 不许写任何东西"

    bound = bind_writing_task(
        journal, project_id="alpha", draft_id="draft-long-1", writing_task_id="task-alpha"
    )
    assert bound["previous_task_id"] == ""
    after = chapter_draft_progress(
        journal, project_id="alpha", session_id=session_id, draft_id="draft-long-1"
    )
    assert after["writing_task_id"] == "task-alpha"
    assert after["staged_segments"] == 1, "补绑不许动已经写下的段"

    again = bind_writing_task(
        journal, project_id="alpha", draft_id="draft-long-1", writing_task_id="task-alpha"
    )
    assert again["already_bound"] is True
    with pytest.raises(StoryStateError, match="chapter_draft_task_conflict"):
        bind_writing_task(
            journal, project_id="alpha", draft_id="draft-long-1", writing_task_id="task-beta"
        )


def test_the_turn_task_binding_is_the_writing_task(tmp_path):
    """通用任务的 id 就是这个回合的写作任务；没有绑定就是空串（不猜）。"""

    import sqlite3

    story, journal, session_id = _store(tmp_path)
    assert journal.task_id_for_turn("turn-without-task") == ""

    task, _created = journal.create_task(
        request_id="writing-task-1",
        title="第一章续写",
        items=[
            {
                "target_kind": "chapter",
                "target_id": "chapter-1",
                "base_version": "revision-1",
                "label": "第一章",
            }
        ],
    )
    # 产品路径由任务批次创建把回合绑上去；这里只验「绑过就查得回来」这一格。
    with sqlite3.connect(story.agent_db_path) as connection:
        connection.execute(
            "INSERT INTO agent_v2_task_batches"
            "(batch_id, project_id, task_id, request_id, request_hash, status, control_version, created_at, updated_at) "
            "VALUES ('batch-1', 'alpha', ?, 'batch-request-1', 'hash', 'planned', 1, 'now', 'now')",
            (task["task_id"],),
        )
        connection.execute(
            "INSERT INTO agent_v2_task_batch_items"
            "(batch_item_id, project_id, task_id, batch_id, item_id, ordinal, turn_id, created_at, updated_at) "
            "VALUES ('bi-1', 'alpha', ?, 'batch-1', 'item-1', 1, 'turn-bound', 'now', 'now')",
            (task["task_id"],),
        )
    assert journal.task_id_for_turn("turn-bound") == task["task_id"]
