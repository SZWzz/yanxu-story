"""作者选定的提纲/蓝图真的进入 worker 输入，不回退到最新（B10）。"""

from __future__ import annotations

import json

import pytest

from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolRejected
from backend.agent_tools import build_story_tool_registry
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore
from backend.story_workflow_sources import freeze_workflow_source

CHAPTER_CONTENT = {"kind": "chapter", "title": "第一章", "goals": [{"id": "goal-1", "text": "灯塔必须出现"}]}
UN_ADOPTED = "尚未采用的工作副本内容"


def _env(tmp_path, project_id: str = "alpha"):
    store = StoryStateStore(tmp_path, project_id=project_id)
    store.create_project(project_id=project_id, name=project_id.title())
    (tmp_path / "章节").mkdir(exist_ok=True)
    (tmp_path / "章节" / "1.md").write_text("章节正文。\n", encoding="utf-8")
    chapter = store.create_chapter(note_path="章节/1.md", title="第一章")
    store.update_chapter(chapter["id"], content_hash="h_body_1", content_length=6)
    chapter = store.get_chapter(chapter["id"])
    return store, chapter


def _outline_run(store, chapter_id: str, run_id: str, outline: str, *, created_at: str) -> str:
    from backend.story_workflow_sources import workflow_result_hash

    result = {"outline": outline}
    with store._connect() as connection:
        connection.execute(
            """
            INSERT INTO narrative_runs
            (id, project_id, chapter_id, kind, idempotency_key, input_json, result_json, error_json,
             input_fingerprint, context_fingerprint, status, created_at, updated_at)
            VALUES (?, ?, ?, 'outline', ?, '{}', ?, NULL, 'fp', 'ctx', 'succeeded', ?, ?)
            """,
            (run_id, store.project_id, chapter_id, f"key-{run_id}", json.dumps(result), created_at, created_at),
        )
    return workflow_result_hash(result)


def _adopt_chapter_blueprint(store, chapter_id: str, goals_text: str = "采用的目标") -> dict:
    service = store.blueprint_service()
    scope_key = f"chapter:{chapter_id}"
    current = service.current(scope_key)
    saved = service.save_draft(
        scope_key=scope_key,
        content={**CHAPTER_CONTENT, "goals": [{"id": "goal-1", "text": goals_text}]},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_bp_save",
    )
    service.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=1,
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_bp_adopt",
    )
    return service.current(scope_key)


def _job_prompt(store, run: dict) -> dict:
    with store._connect() as connection:
        row = connection.execute(
            "SELECT input_json FROM story_jobs WHERE id = ? AND project_id = ?",
            (run["job_id"], store.project_id),
        ).fetchone()
    assert row is not None, "run 应该已经排了一个 durable job"
    job_input = json.loads(row["input_json"])
    return json.loads(job_input["prompt"])


def test_the_chosen_outline_reaches_the_worker_prompt_instead_of_the_latest(tmp_path):
    store, chapter = _env(tmp_path)
    scope_key = f"chapter:{chapter['id']}"
    o1_hash = _outline_run(store, chapter["id"], "run_o1", "O1 提纲内容", created_at="2026-10-04T00:00:01Z")
    _outline_run(store, chapter["id"], "run_o2", "O2 提纲内容", created_at="2026-10-04T00:00:09Z")

    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_o1",
        "result_hash": o1_hash, "base_revision_id": chapter["current_revision_id"],
    })
    run = NarrativeStore(store).create_run(
        chapter_id=chapter["id"], kind="draft", workflow_source=snapshot,
    )

    assert run["input"]["previous_run_id"] == "run_o1"
    assert run["input"]["previous_result"] == {"outline": "O1 提纲内容"}
    prompt = _job_prompt(store, run)
    assert prompt["previous_step"]["run_id"] == "run_o1"
    assert prompt["previous_step"]["result"] == {"outline": "O1 提纲内容"}
    assert prompt["workflow_source"]["id"] == "run_o1"
    assert prompt["workflow_source"]["hash"] == o1_hash
    assert scope_key  # 章身份来自服务端
    assert "O2 提纲内容" not in json.dumps(prompt, ensure_ascii=False)


def test_the_working_copy_never_reaches_the_prompt_when_a_version_is_adopted(tmp_path):
    store, chapter = _env(tmp_path)
    adopted = _adopt_chapter_blueprint(store, chapter["id"])
    service = store.blueprint_service()
    # 一份**没有采用**的工作副本，带着只应存在于作者本地的文字。
    service.save_draft(
        scope_key=f"chapter:{chapter['id']}",
        content={**CHAPTER_CONTENT, "author_notes": UN_ADOPTED},
        base_content_hash=adopted["content_hash"],
        base_adopted_revision_id=adopted["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_working_copy",
    )

    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "blueprint_draft", "chapter_id": chapter["id"],
        "blueprint_revision_id": adopted["adopted_revision_id"],
        "blueprint_hash": adopted["content_hash"],
        "base_revision_id": chapter["current_revision_id"],
        "book_revision_id": adopted["target_ref"]["book_revision_id"],
        "book_hash": adopted["target_ref"]["book_hash"],
    })
    run = NarrativeStore(store).create_run(
        chapter_id=chapter["id"], kind="draft", workflow_source=snapshot,
    )

    prompt = _job_prompt(store, run)
    payload = json.dumps(prompt, ensure_ascii=False)
    assert prompt["workflow_source"]["hash"] == adopted["content_hash"]
    assert prompt["workflow_source"]["plan_layers"]["chapter_adopted_blueprint"]["goals"] == [
        {"id": "goal-1", "text": "采用的目标"}
    ]
    assert UN_ADOPTED not in payload
    # 全书计划是参考层，不是事实层。
    assert prompt["workflow_source"]["precedence"][2] == "book_plan_reference"
    assert "不是已发生的事实" in prompt["workflow_source"]["note"]


def _context(store: StoryStateStore, *, chapter_id: str | None, workflow_source: dict | None = None) -> AgentToolContext:
    snapshot: dict = {"chapter_id": chapter_id} if chapter_id else {}
    if workflow_source is not None:
        snapshot["author_workflow_source"] = workflow_source
    return AgentToolContext(
        project_id=store.project_id,
        session_id="s1",
        turn_id="turn_1",
        run_id="run_1",
        attempt_id="attempt_1",
        store=store,
        notes_root=store.vault_root,
        context_snapshot=snapshot,
        tool_call_id="call_1",
    )


def _create_run_via_tool(context: AgentToolContext, chapter_id: str) -> dict:
    import asyncio

    registry = build_story_tool_registry()
    return asyncio.run(registry.invoke_tool_neutral(
        "create_story_narrative_run", context, "call_1",
        {"chapter_id": chapter_id, "kind": "draft"},
    ))


def test_the_agent_tool_boundary_freezes_the_authors_choice(tmp_path):
    """浏览器只给引用；冻结与内容读取都发生在服务端的 run 创建路径上。"""

    store, chapter = _env(tmp_path)
    o1_hash = _outline_run(store, chapter["id"], "run_o1", "O1 提纲内容", created_at="2026-10-04T00:00:01Z")
    _outline_run(store, chapter["id"], "run_o2", "O2 提纲内容", created_at="2026-10-04T00:00:09Z")
    context = _context(store, chapter_id=chapter["id"], workflow_source={
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_o1",
        "result_hash": o1_hash, "base_revision_id": chapter["current_revision_id"],
    })

    result = _create_run_via_tool(context, chapter["id"])

    # 工具返回的是面向模型的投影；输入要用真实的持久行来验。
    stored = NarrativeStore(store).get_run(result["run"]["id"], sync_job=False)
    assert stored["input"]["previous_run_id"] == "run_o1"
    prompt = _job_prompt(store, {"job_id": stored["job_id"]})
    assert prompt["previous_step"]["result"] == {"outline": "O1 提纲内容"}
    assert "O2 提纲内容" not in json.dumps(prompt, ensure_ascii=False)


def test_the_tool_boundary_refuses_a_foreign_or_overloaded_reference(tmp_path):
    store, chapter = _env(tmp_path)
    other = store.create_chapter(note_path="章节/2.md", title="第二章")
    o1_hash = _outline_run(store, chapter["id"], "run_o1", "O1", created_at="2026-10-04T00:00:01Z")

    foreign = _context(store, chapter_id=chapter["id"], workflow_source={
        "kind": "outline_draft", "chapter_id": other["id"], "run_id": "run_o1",
        "result_hash": o1_hash, "base_revision_id": chapter["current_revision_id"],
    })
    with pytest.raises(ToolRejected) as mismatch:
        _create_run_via_tool(foreign, chapter["id"])
    assert "workflow_source_mismatch" in str(mismatch.value)

    overloaded = _context(store, chapter_id=chapter["id"], workflow_source={
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_o1",
        "result_hash": o1_hash, "base_revision_id": chapter["current_revision_id"],
        "provider": "openai",
    })
    with pytest.raises(ToolRejected):
        _create_run_via_tool(overloaded, chapter["id"])


def test_the_worker_refuses_to_dispatch_when_the_frozen_source_went_stale(tmp_path):
    """派发前复核：冻结来源不再成立就不能拿它当输入（不调 provider）。

    用 Agent 工具路径创建 run：只有它会带上可重放的上文清单（直接 create_run 没有来源选择时，
    既有的上下文门会先拒）。这样先过旧门，再撞到我加的那一格。
    """

    from backend.story_job_worker import StoryJobWorker

    store, chapter = _env(tmp_path)
    chapter = store.get_chapter(chapter["id"])
    o1_hash = _outline_run(store, chapter["id"], "run_o1", "O1 提纲", created_at="2026-10-04T00:00:01Z")
    context = _context(store, chapter_id=chapter["id"], workflow_source={
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_o1",
        "result_hash": o1_hash, "base_revision_id": chapter["current_revision_id"],
    })
    result = _create_run_via_tool(context, chapter["id"])
    run_id = result["run"]["id"]

    with store._connect() as connection:
        row = connection.execute(
            "SELECT job_id FROM narrative_runs WHERE id = ? AND project_id = ?",
            (run_id, store.project_id),
        ).fetchone()
        job_id = str(row["job_id"])
        job_row = connection.execute(
            "SELECT input_json FROM story_jobs WHERE id = ? AND project_id = ?",
            (job_id, store.project_id),
        ).fetchone()
    job = {"id": job_id, "input": json.loads(job_row["input_json"])}

    worker = StoryJobWorker(store, worker_id="w1", notes_root=tmp_path)
    assert worker._narrative_context_error(job) is None

    # 正文前进一版：冻结来源不再基于当前正史。
    store.update_chapter(chapter["id"], content_hash="h_body_2", content_length=6)

    error = worker._narrative_context_error(job)
    assert error is not None
    assert error["code"] == "workflow_source_stale"


def test_a_source_from_another_chapter_is_refused_by_create_run(tmp_path):
    store, chapter = _env(tmp_path)
    other = store.create_chapter(note_path="章节/2.md", title="第二章")
    o1_hash = _outline_run(store, chapter["id"], "run_o1", "O1", created_at="2026-10-04T00:00:01Z")
    snapshot = freeze_workflow_source(store, tmp_path, {
        "kind": "outline_draft", "chapter_id": chapter["id"], "run_id": "run_o1",
        "result_hash": o1_hash, "base_revision_id": chapter["current_revision_id"],
    })

    from backend.story_narrative import NarrativeError

    with pytest.raises(NarrativeError) as refused:
        NarrativeStore(store).create_run(
            chapter_id=other["id"], kind="draft", workflow_source=snapshot,
        )
    assert getattr(refused.value, "code", None) == "workflow_source_mismatch"
