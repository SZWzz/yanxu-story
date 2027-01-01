"""Creative decisions are suggestions. Only admitted requests may change control."""
from __future__ import annotations

import asyncio

import pytest

from backend.agent_core.messages import content_text
from backend.agent_core.types import StopReason
from backend.agent_service import AgentService
from backend.agent_service_run_state import AgentContextPreviewConflict
from backend.story_creation_guidance import read_creation_guide
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_core_service_flow import _said, _text, stepping, tool_call


@pytest.fixture
def workspace(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="夜航员")
    notes = tmp_path / "notes"
    notes.mkdir()
    scripts = []
    service = AgentService(lambda _: story, lambda _: notes, stream_fn_factory=lambda **_: scripts.pop(0))
    sid = service.create_session("alpha", authorization_mode="auto")["id"]
    return story, notes, service, sid, scripts


@pytest.mark.parametrize(("prompt", "step"), [
    ("如果写第一章，冲突会不会太早", "choose_chapter"),
    ("能不能连写第1到第3章？", "choose_range"),
    ("我要不要重推局部剧情？", "choose_plot"),
    ("先讨论一下重推节点的效果", "choose_plot"),
    ("如果要生成剧情图，应该准备什么？", "choose_plot"),
    ("如果写正文会不会显得突兀？", "choose_chapter"),
    ("假如连写第1到第3章", "choose_range"),
])
def test_ambiguous_task_is_only_a_handoff(prompt, step):
    from backend.agent_plot_flow import bind_plot_request, planning_mode
    from backend.agent_plot_range import resolve_range
    context = {}
    assert resolve_range(None, "alpha", "s", None, prompt, context) is None
    assert planning_mode(prompt, context) == ""
    bind_plot_request(None, "alpha", "s", None, prompt, context, None)
    assert "_plot_phase" not in context and context.get("_workflow_offer") == step
    assert planning_mode(prompt, {"workflow": "continue_chapter"}) == "continue"


def test_quoted_chapter_commands_are_not_tasks():
    from backend.agent_plot_flow import planning_mode
    from backend.agent_plot_range import resolve_range
    for text in ("请翻译：『写第一章』", "请翻译：『连写第1至3章』", "> 写第一章", "```连写第1到第3章```"):
        assert planning_mode(text, {}) == ""
        assert resolve_range(None, "alpha", "s", None, text, {}) is None


def test_preview_pins_task_and_ordered_chapters(workspace):
    story, notes, service, sid, _ = workspace
    ids = []
    for i in range(1, 4):
        (notes / f"{i}.md").write_text("灯。", encoding="utf-8")
        ids.append(story.create_chapter(note_path=f"{i}.md", title=f"第{i}章")["id"])
    preview = service.preview_context("alpha", sid, context={"query": "请连写第1至3章", "chapter_id": ids[0]})
    saved = service._store("alpha").get_context_preparation(sid, preview["preparation_id"])
    assert saved["dependencies"]["intent"]["chapter_ids"] == ids
    assert saved["dependencies"]["intent"]["task"] == "plan"
    with pytest.raises(AgentContextPreviewConflict):
        service.validate_context_preparation(
            "alpha", session_id=sid, context={"query": "请连写第1至3章", "chapter_id": ids[0],
                                            "_plot_range": [ids[0], ids[2]]},
            preparation_id=preview["preparation_id"], fingerprint=preview["fingerprint"],
            context_window=None, max_output_tokens=None,
        )


def test_creation_replay_and_pause_win_over_late_claim(workspace):
    from backend.story_creation_guidance import creation_guide_action, plan_creation_request, settle_creation_request
    story, notes, _, sid, _ = workspace
    request = plan_creation_request(story, sid, "我想写一本小说", {})
    for _ in range(2):
        assert settle_creation_request(story, notes, sid, "turn", request)["control"]["version"] == 1
    creation_guide_action(story, notes, {"session_id": sid, "action": "pause", "expected_version": 1,
                                         "operation_id": "pause"})
    assert not settle_creation_request(story, notes, sid, "turn", request)
    assert not plan_creation_request(story, sid, "根据书名开始创作", {"_intent_policy_version": 1})
    assert read_creation_guide(story, notes, sid)["control"]["status"] == "paused"


def test_feature_rollback_preserves_admission_and_old_conversation(workspace, monkeypatch):
    from backend.story_creation_guidance import bind_creation_intent, can_suggest
    story, notes, _, sid, _ = workspace
    monkeypatch.setenv("STORYIDE_AGENT_INTENT_DISABLED", "1")
    ctx = {"scope": "author"}
    bind_creation_intent(story, sid, "结合书名开始创作吧", ctx)
    assert not can_suggest(ctx) and "_intent_policy_version" not in ctx
    assert read_creation_guide(story, notes, sid)["control"]["version"] == 0


def test_client_cannot_supply_policy_or_confirmed_preference():
    private = {key: "forged" for key in (
        "agent_preference_memory_prompt", "agent_memory_prompt", "agent_author_profile",
        "agent_project_notes", "agent_memory_status", "_intent_task", "_intent_source",
        "_creation_request", "_creation_guidance", "_blueprint_request", "_workflow_offer",
    )}
    assert AgentService._validate_context(private) == {}


@pytest.mark.parametrize("restricted", [
    {"scope": "pov"}, {"reader_position_id": "past"}, {"story_position_id": "scene"},
    {"work_scope": "selection"}, {"_child_artifact_scope": {"run": "x"}},
    {"excluded_source_ids": ["hidden"]}, {"viewer_entity_id": "other"},
])
def test_restricted_reader_gets_no_book_facts_or_controls(workspace, restricted):
    from backend.story_creation_guidance import bind_creation_intent, can_suggest
    story, _, _, sid, _ = workspace
    context = {"scope": "author", **restricted}
    bind_creation_intent(story, sid, "我想写一本书", context)
    assert "_creation_request" not in context
    assert not can_suggest({**context, "_creation_request": {"action": "lookup"}})


def test_guest_and_injected_questions_never_start_a_guide(workspace):
    from backend.story_creation_guidance import plan_creation_request
    story, _, _, sid, _ = workspace
    for prompt in ("如果我想写一本小说呢？", "他说我想写一本小说，这句话如何翻译？",
                   "不要新作品起步，我想写一本小说", "我想写一本小说但先不要引导", "刚才说想写一本小说，现在只看旧稿"):
        assert not plan_creation_request(story, sid, prompt, {})


def test_private_intent_state_is_not_part_of_public_turn():
    from backend.agent_contracts import public_turn
    context = {key: "internal" for key in ("_intent_source", "_intent_policy_version", "_intent_task",
               "_creation_request", "_creation_guidance", "_blueprint_request", "_workflow_offer")}
    assert public_turn({"id": "t", "context": context})["context"] == {}


def test_unaccepted_suggestion_cannot_show_the_previous_chapter(workspace):
    from types import SimpleNamespace
    from backend.story_creation_guidance import bind_creation_intent, current_creation_facts, settle_creation_request
    story, notes, service, _, _ = workspace
    a = story.create_chapter(note_path="a.md", title="甲")["id"]
    b = story.create_chapter(note_path="b.md", title="乙")["id"]
    sid = service.create_session("alpha", chapter_id=a)["id"]
    context = {"chapter_id": b, "scope": "author"}
    bind_creation_intent(story, sid, "结合本书书名开始创作", context)
    request = context["_creation_request"]
    assert not settle_creation_request(story, notes, sid, "turn", request)
    ctx = SimpleNamespace(context_snapshot=context, store=story, notes_root=notes, project_id="alpha", session_id=sid)
    assert current_creation_facts(ctx) == {"phase": "unknown", "next_step": None}
    assert read_creation_guide(story, notes, sid)["control"]["version"] == 0


def test_declined_or_stale_guide_never_returns_a_live_suggestion(workspace):
    from types import SimpleNamespace
    from backend.story_creation_guidance import bind_creation_intent, creation_guide_action, current_creation_facts
    story, notes, _, sid, _ = workspace
    context = {"scope": "author"}
    bind_creation_intent(story, sid, "故事从何处起笔", context)
    ctx = SimpleNamespace(context_snapshot=context, store=story, notes_root=notes, project_id="alpha", session_id=sid)
    assert current_creation_facts(ctx)["phase"] == "exploring"
    for i, name in enumerate(["start", "pause", "resume"]):
        creation_guide_action(story, notes, {"session_id": sid, "action": name, "expected_version": i,
                                              "operation_id": name})
        assert current_creation_facts(ctx)["phase"] == "unknown"


def test_rollout_allowlist_keeps_policy_on_accepted_turn(workspace, monkeypatch):
    from backend.story_creation_guidance import bind_creation_intent, can_suggest
    story, _, _, sid, _ = workspace
    monkeypatch.setenv("STORYIDE_AGENT_INTENT_PROJECTS", "beta")
    ordinary = {"scope": "author"}
    bind_creation_intent(story, sid, "从书名开始创作", ordinary)
    assert not can_suggest(ordinary)
    monkeypatch.setenv("STORYIDE_AGENT_INTENT_PROJECTS", "alpha, beta")
    accepted = {"scope": "author"}
    bind_creation_intent(story, sid, "从书名开始创作", accepted)
    monkeypatch.setenv("STORYIDE_AGENT_INTENT_DISABLED", "1")
    assert can_suggest(accepted)


def test_brainstorm_and_plan_do_not_turn_feedback_into_authorization():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "skills"
    for skill in ("story-brainstorm", "story-plan"):
        text = (root / skill / "SKILL.md").read_text(encoding="utf-8")
        assert "认可文风" in text and "续章" in text


@pytest.mark.asyncio
async def test_range_handoff_does_not_enqueue_even_if_model_requests_it(workspace):
    from backend.story_creation_guidance import latest_creation_suggestion
    from backend.story_plot import PlotService
    from backend.story_plot_batch import PlotBatchService
    story, notes, service, sid, _ = workspace
    try:
        turn, _ = await _send(
            workspace, "range", "如果我想连写第1至3章，要准备什么？",
            _said(tool_call("discover", "request_tool_capabilities", {"groups": ["story.context"]}),
                  stop=StopReason.TOOL_USE),
            _said(tool_call("choose", "suggest_creation_step", {"step": "choose_range"}),
                  stop=StopReason.TOOL_USE),
        )
        assert turn["context"]["_intent_task"] == "chat"
        assert not turn["context"].get("_plot_range")
        assert not PlotBatchService(PlotService(story)).list_session(sid)
        assert latest_creation_suggestion(story, sid, read_creation_guide(story, notes, sid)) == {
            "step": "choose_range", "turn_id": turn["id"],
        }
        assert any(e["payload"]["outcome"] == "success" for e in service.timeline("alpha", sid)["events"]
                   if e["type"] == "tool_finished" and e["payload"]["tool_name"] == "suggest_creation_step")
    finally:
        await service.shutdown()


async def _send(workspace, request, prompt, *messages, context=None):
    _, _, service, sid, scripts = workspace
    script = stepping(*messages, _said(_text("固定回复，仅验证宿主行为。")))
    scripts.append(script)
    submitted = await service.submit_message("alpha", sid, request_id=request, provider="fake",
                                             content=prompt, context=context or {})
    async with asyncio.timeout(30):
        while True:
            turn = service._store("alpha").get_turn(submitted.turn["id"])
            if turn["status"] not in {"running", "queued"}:
                assert turn["status"] == "succeeded", (turn["status"], turn["error_message"])
                return turn, script
            await asyncio.sleep(.02)


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt", ["我想写一本小说", "结合本书书名《夜航员》，开始创作吧"])
async def test_rejection_cannot_start_or_resume(workspace, prompt):
    story, notes, service, sid, _ = workspace
    try:
        with pytest.raises(AgentContextPreviewConflict, match="missing or expired"):
            await service.submit_message("alpha", sid, request_id="stale", content=prompt, provider="fake",
                                         context={"context_preparation_id": "missing", "context_fingerprint": "old"})
        assert not service._store("alpha").list_turns(sid)
        assert read_creation_guide(story, notes, sid)["control"]["version"] == 0
    finally:
        await service.shutdown()


def workflow_call(action="prepare", workflow="book_creation"):
    return _said(tool_call("work", "creative_workflow", {"action": action, "workflow": workflow}),
                 stop=StopReason.TOOL_USE)


@pytest.mark.asyncio
async def test_workflow_model_prepares_an_unclassified_idea_and_carries_across_restart(workspace):
    from backend.story_creation_guidance import latest_creation_suggestion
    story, notes, service, sid, scripts = workspace
    try:
        turn, script = await _send(workspace, "w1", "一艘渡船，靠着人们的回忆开往天亮。能从这里出发吗？", workflow_call())
        assert "creative_workflow" in content_text(script.calls[0][1].messages[0].content)
        assert turn["context"]["_creative_workflow_version"] == 1
        assert "_creative_workflow_version" not in service._store("alpha").public_turn(turn)["context"]
        results = [event["payload"] for event in service.timeline("alpha", sid)["events"]
                   if event["type"] == "tool_finished"]
        assert len(results) == 1 and results[0]["outcome"] == "success", str(results)[:300]
        result = results[0]["result"]
        assert result["workflow"] == "book_creation" and result["step"] == "discuss_book"
        assert result["evidence"]["book"]["alignment"] == "empty"
        assert result["status"] == "suggested"
        assert latest_creation_suggestion(story, sid, read_creation_guide(story, notes, sid)) == {
            "step": "discuss_book", "turn_id": turn["id"]}
        await service.shutdown()
        service = AgentService(lambda _: story, lambda _: notes, stream_fn_factory=lambda **_: scripts.pop(0))
        workspace = (story, notes, service, sid, scripts)
        for n, prompt in enumerate(("他只是没适应。", "文风轻快些", "对白有点刻意", "这个文风还可以")):
            current, script = await _send(workspace, f"continue-{n}", prompt)
            frozen = current["context"]["_creation_guidance"]
            assert frozen["phase"] == "exploring"
            assert current["context"]["_creation_request"]["action"] == "follow"
            assert "不续写" in content_text(script.calls[0][1].messages[0].content)
            facts = read_creation_guide(story, notes, sid)
            assert facts["control"]["version"] == 0
            assert latest_creation_suggestion(story, sid, facts) == {"step": "discuss_book", "turn_id": current["id"]}
            assert not service._store("alpha").list_operations(current["id"])
        assert not story.list_chapters() and not story.list_entities()
    finally:
        await service.shutdown()


@pytest.mark.asyncio
async def test_workflow_idle_continues_without_tool_and_dismissal_is_authoritative(workspace):
    from backend.story_creation_guidance import creation_guide_action, latest_creation_suggestion
    story, notes, service, sid, _ = workspace
    try:
        old, _ = await _send(workspace, "a", "结合书名开始创作吧")
        nxt, _ = await _send(workspace, "b", "这个文风还可以")
        facts = read_creation_guide(story, notes, sid)
        assert nxt["context"].get("_creation_guidance", {}).get("phase") == "exploring"
        assert latest_creation_suggestion(story, sid, facts) == {"step": "discuss_book", "turn_id": nxt["id"]}
        data = {"action": "dismiss", "session_id": sid, "operation_id": "close", "expected_version": 0,
                "expected_fingerprint": facts["fingerprint"], "instance": facts["instance"],
                "suggestion_turn_id": old["id"]}
        from backend.story_state_base import StoryRevisionError
        with pytest.raises(StoryRevisionError):
            creation_guide_action(story, notes, data)
        data["suggestion_turn_id"] = nxt["id"]
        receipt = creation_guide_action(story, notes, data)
        assert receipt["control"]["status"] == "dismissed"
        assert creation_guide_action(story, notes, data) == receipt
        muted, _ = await _send(workspace, "c", "准备开始创作吧")
        assert "_creative_workflow_version" not in muted["context"]
        assert not latest_creation_suggestion(story, sid, read_creation_guide(story, notes, sid))
        resumed, _ = await _send(workspace, "d", "恢复起步")
        assert resumed["context"]["_creation_guidance"]["control"]["status"] == "active"
    finally:
        await service.shutdown()


@pytest.mark.asyncio
async def test_workflow_inspection_only_and_legacy_isolation(workspace, monkeypatch):
    from backend.story_creation_guidance import latest_creation_suggestion
    story, notes, service, sid, _ = workspace
    try:
        turn, _ = await _send(workspace, "check", "这本书目前到哪了", workflow_call("inspect"))
        results = [e["payload"] for e in service.timeline("alpha", sid)["events"] if e["type"] == "tool_finished"]
        assert results[0]["outcome"] == "success" and results[0]["result"]["status"] == "inspected"
        assert "evidence" not in results[0]["result"]
        assert latest_creation_suggestion(story, sid, read_creation_guide(story, notes, sid)) is None
        monkeypatch.setenv("STORYIDE_CREATIVE_WORKFLOW_DISABLED", "1")
        legacy, script = await _send(workspace, "legacy", "结合书名开始创作吧", context={"_creative_workflow_version": 1})
        assert "_creative_workflow_version" not in legacy["context"]
        assert "creative_workflow" not in content_text(script.calls[0][1].messages[0].content)
        assert legacy["context"]["_intent_policy_version"] == 1
    finally:
        await service.shutdown()


def test_workflow_only_exposes_reads_before_review_and_checks_again_at_dispatch(workspace):
    from types import SimpleNamespace
    from backend.agent_tools import build_story_tool_registry
    from backend.story_creation_guidance import bind_creation_intent
    story, _, _, sid, _ = workspace
    snapshot = {"scope": "author"}
    bind_creation_intent(story, sid, "根据书名开始创作吧", snapshot)
    ctx = SimpleNamespace(context_snapshot=snapshot, authorization_mode="full")
    registry = build_story_tool_registry()
    visible = {d.name for d in registry.visible_definitions(ctx)}
    assert {"creative_workflow", "read_blueprint", "ask_user_question", "list_story_entities"} <= visible
    assert not visible.intersection({"write_file", "apply_patch", "run_bash", "create_story_narrative_run",
                                     "write_material_change", "stage_story_changeset", "stage_blueprint_proposal"})
    from backend.story_creation_guidance import workflow_allows_tool
    assert not workflow_allows_tool(snapshot, registry.get("write_file"))
    snapshot["_blueprint_request"] = {"scope_key": "book", "outline_only": True}
    assert workflow_allows_tool(snapshot, registry.get("stage_blueprint_proposal"))
    assert not workflow_allows_tool(snapshot, registry.get("apply_patch"))


def test_workflow_prepares_review_when_manual_draft_already_exists(workspace):
    story, notes, _, sid, _ = workspace
    service = story.blueprint_service()
    book = service.current("book")
    service.save_draft(scope_key="book", content=book["content"] | {"premise": "旧稿私有文字"},
                       base_content_hash=book["content_hash"], base_adopted_revision_id=None,
                       base_book_revision_id=None, operation_id="manual")
    guide = read_creation_guide(story, notes, sid)
    assert guide["phase"] == "blueprint_review"
    assert "旧稿私有文字" not in str(guide)


def test_workflow_restoring_an_earlier_book_invalidates_preparation_and_requires_review(workspace):
    from backend.agent_tool_contracts import AgentToolContext
    from backend.story_creation_guidance import (
        bind_creation_intent, creation_guide_action, creative_workflow, settle_creation_request,
    )
    from backend.story_state_base import StoryStateError
    story, notes, _, sid, _ = workspace
    service = story.blueprint_service()

    def adopt(number):
        book = service.current("book")
        draft = service.stage_proposal(
            target_snapshot=book["target_ref"], content=book["content"] | {"premise": number},
            source={"session_id": sid}, operation_id="save-" + number,
        )["proposal"]
        return service.adopt(draft_id=draft["id"], expected_draft_revision=draft["revision"],
                             expected_current_hash=book["content_hash"],
                             expected_adopted_revision_id=book["adopted_revision_id"],
                             operation_id="adopt-" + number)["revision_id"]

    def context():
        snapshot = {"scope": "author"}
        bind_creation_intent(story, sid, "继续梳理开篇资料", snapshot)
        snapshot["_creation_guidance"] = settle_creation_request(
            story, notes, sid, "current-turn", snapshot["_creation_request"])
        return AgentToolContext(project_id="alpha", session_id=sid, turn_id="t", run_id="r", attempt_id="a",
                                store=story, notes_root=notes, context_snapshot=snapshot)

    adopt("first")
    commit = story.create_commit(message="before rewrite")
    second = adopt("second")
    creation_guide_action(story, notes, {"session_id": sid, "action": "start", "expected_version": 0,
                                         "operation_id": "start"})
    ctx = context()
    assert creative_workflow(ctx, "inspect", "book_creation")["step"] == "discuss_materials"
    story.restore_commit(commit["id"])
    assert service.current("book")["adopted_revision_id"] != second
    with pytest.raises(StoryStateError):
        creative_workflow(ctx, "prepare", "material_building")
    result = creative_workflow(context(), "prepare", "material_building")
    assert result["step"] == "review_book"
    assert result["checkpoint"]["reason"] == "source_changed"
    assert result["checkpoint"]["handoff"] == "author"
    assert "evidence" not in result
    assert read_creation_guide(story, notes, sid)["control"]["source_book_revision_id"] == second


def test_workflow_rejects_unsupported_actions_and_stale_control(workspace):
    from types import SimpleNamespace
    from backend.story_creation_guidance import bind_creation_intent, creative_workflow, creation_guide_action
    from backend.story_state_base import StoryStateError
    story, notes, _, sid, _ = workspace
    snapshot = {"scope": "author"}
    bind_creation_intent(story, sid, "结合书名开始创作吧", snapshot)
    ctx = SimpleNamespace(context_snapshot=snapshot, store=story, project_id="alpha", session_id=sid, notes_root=notes)
    for action, scope in [("advance", "book_creation"), ("prepare", "chapter_writing"), ("adopt", "book_creation")]:
        with pytest.raises(StoryStateError):
            creative_workflow(ctx, action, scope)
    assert read_creation_guide(story, notes, sid)["control"]["version"] == 0
    creation_guide_action(story, notes, {"session_id": sid, "action": "dismiss", "expected_version": 0,
                                         "operation_id": "dismiss"})
    with pytest.raises(StoryStateError):
        creative_workflow(ctx, "prepare", "book_creation")


@pytest.mark.asyncio
@pytest.mark.parametrize(("opening", "status"), [
    ("结合本书书名《夜航员》，开始创作吧", "idle"),
    ("我想写一本小说《夜航员》", "active"),
])
async def test_five_turns_guidance_and_feedback_are_not_adoption(workspace, opening, status):
    story, notes, service, sid, _ = workspace
    try:
        prompts = [opening, "他害怕白天，和胆小没有关系", "我想要轻快的文风", "对白再短些", "这个文风还可以"]
        for i, prompt in enumerate(prompts):
            turn, script = await _send(workspace, str(i), prompt)
            snapshot = turn["context"]
            assert snapshot.get("_intent_policy_version") == 1
            assert snapshot["_intent_source"] == "author"
            assert snapshot["_intent_task"] == "chat"
            instructions = content_text(script.calls[0][1].messages[0].content)
            assert "认可文风" in instructions and "续章" in instructions
            if not i or status == "active":
                guide = snapshot["_creation_guidance"]
                assert guide["phase"] == "exploring" and guide["control"]["status"] == status
                assert "全书蓝图" in instructions and "exploring" in instructions
            assert not turn.get("pending_interaction")
            assert read_creation_guide(story, notes, sid)["control"]["status"] == status
        assert not story.list_chapters() and not story.list_entities()
        with story._connect() as connection:
            assert not connection.execute("SELECT 1 FROM story_blueprint_drafts WHERE project_id='alpha'").fetchone()
        assert not service._store("alpha").list_interactions(turn["id"])
    finally:
        await service.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt", ["结合书名开始创作吧", "继续"])
async def test_existing_proposal_is_the_only_suggested_review(workspace, prompt):
    from backend.story_creation_guidance import latest_creation_suggestion
    story, notes, service, sid, _ = workspace
    try:
        blueprints = story.blueprint_service()
        book = blueprints.current("book")
        draft = blueprints.stage_proposal(
            target_snapshot=book["target_ref"], content=book["content"] | {"premise": "一座失眠的城市"},
            source={"session_id": sid}, operation_id="pending",
        )["proposal"]
        turn, script = await _send(workspace, "revisit", prompt)
        guide = read_creation_guide(story, notes, sid)
        assert guide["control"]["version"] == 0
        assert guide["blueprint"]["draft_id"] == draft["id"]
        assert latest_creation_suggestion(story, sid, guide) == {"step": "review_book", "turn_id": turn["id"]}
        instructions = content_text(script.calls[0][1].messages[0].content)
        assert "从零开始先讨论" not in instructions
        assert not story.list_chapters() and not guide["blueprint"]["adopted_revision_id"]
    finally:
        await service.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("implicit", [True, False])
async def test_unknown_manuscript_calls_for_clarification_without_starting(workspace, implicit):
    from backend.story_creation_guidance import latest_creation_suggestion
    story, notes, service, sid, _ = workspace
    try:
        if implicit:
            with story._connect() as db:
                db.execute("UPDATE projects SET is_implicit=1 WHERE id='alpha'")
        else:
            (notes / "旧稿").mkdir()
        _, script = await _send(workspace, "unknown", "结合本书书名开始创作吧")
        instructions = content_text(script.calls[0][1].messages[0].content)
        assert "先确认是沿用旧稿还是从零开始" in instructions
        guide = read_creation_guide(story, notes, sid)
        assert guide["control"]["version"] == 0
        assert latest_creation_suggestion(story, sid, guide) is None
    finally:
        await service.shutdown()


@pytest.mark.asyncio
async def test_model_can_recover_a_miss_by_discovery_without_starting(workspace):
    story, notes, service, sid, _ = workspace
    try:
        turn, _ = await _send(
            workspace, "discovery", "一盏灯引着鲸离开山谷，能从这里出发吗",
            _said(tool_call("discover", "request_tool_capabilities", {"groups": ["story.context"]}),
                  stop=StopReason.TOOL_USE),
            _said(tool_call("current", "get_current_context", {}), stop=StopReason.TOOL_USE),
            _said(tool_call("suggest", "suggest_creation_step", {"step": "discuss_book"}),
                  stop=StopReason.TOOL_USE),
        )
        events = service.timeline("alpha", sid)["events"]
        receipts = [e["payload"] for e in events if e["type"] == "tool_finished"]
        assert [r["outcome"] for r in receipts] == ["success"] * 3, str(receipts)[:700]
        assert receipts[1]["result"]["creation"]["next_step"] == "discuss_book"
        assert receipts[2]["result"]["step"] == "discuss_book"
        from backend.story_creation_guidance import latest_creation_suggestion
        suggestion = latest_creation_suggestion(story, sid, read_creation_guide(story, notes, sid))
        assert suggestion == {"step": "discuss_book", "turn_id": turn["id"]}
        assert not turn["context"].get("_plot_phase")
        assert read_creation_guide(story, notes, sid)["control"]["version"] == 0
        assert not story.list_chapters()
    finally:
        await service.shutdown()


@pytest.mark.asyncio
async def test_guidance_prefills_allow_a_proposal_only_on_the_save_turn(workspace):
    """Exercise both Composer prefills through the same live Auto session."""
    from backend.story_creation_guidance import creation_guide_action
    from tests.test_agent_blueprint_tools import _proposal_args
    story, notes, service, sid, _ = workspace
    try:
        turn, _ = await _send(workspace, "open", "结合书名《夜航员》，开始创作吧")
        guide = read_creation_guide(story, notes, sid)
        creation_guide_action(story, notes, {
            "session_id": sid, "action": "start", "expected_version": 0, "operation_id": "accept",
            "instance": guide["instance"], "expected_fingerprint": guide["fingerprint"],
            "suggestion_turn_id": turn["id"],
        })
        blueprints = story.blueprint_service()
        args = _proposal_args(blueprints, "book", {"structure": "灯塔在白天消失。"})
        for label, prompt, expected in [
            ("discuss", "请沿用我们已聊清的方向，梳理全书蓝图。先给简短骨架，标明已定与待定，只讨论，暂不保存或建档。", 0),
            ("save", "请将本对话当前讨论的全书蓝图草案保存为可审阅的蓝图提案，先核对当前版本。不要采用，也不要创建资料或正文。", 1),
        ]:
            await _send(
                workspace, label, prompt,
                _said(tool_call("discover", "request_tool_capabilities", {"groups": ["story.blueprint.propose"]}),
                      stop=StopReason.TOOL_USE),
                _said(tool_call("read", "read_blueprint", {"scope_key": "book"}), stop=StopReason.TOOL_USE),
                _said(tool_call("stage", "stage_blueprint_proposal", args), stop=StopReason.TOOL_USE),
            )
            assert len(blueprints.drafts("book")["items"]) == expected
            assert not blueprints.current("book")["adopted_revision_id"]
            assert not story.list_chapters() and not story.list_entities()
        assert read_creation_guide(story, notes, sid)["phase"] == "blueprint_review"
    finally:
        await service.shutdown()


@pytest.mark.asyncio
async def test_offer_uses_current_reply_and_version_with_idempotent_replay(workspace):
    from backend.story_creation_guidance import creation_guide_action, latest_creation_suggestion
    from backend.story_state_base import StoryRevisionError
    story, notes, service, sid, _ = workspace
    try:
        async def offer(key):
            turn, _ = await _send(workspace, key, "从本书的书名开始创作吧")
            guide = read_creation_guide(story, notes, sid)
            assert latest_creation_suggestion(story, sid, guide) == {"step": "discuss_book", "turn_id": turn["id"]}
            return {"session_id": sid, "action": "start", "expected_version": 0, "operation_id": key,
                    "instance": guide["instance"], "expected_fingerprint": guide["fingerprint"],
                    "suggestion_turn_id": turn["id"]}
        old = await offer("old")
        data = await offer("current")
        for stale in [old, {**data, "instance": "wrong"}, {**data, "expected_fingerprint": "wrong"}]:
            with pytest.raises(StoryRevisionError):
                creation_guide_action(story, notes, stale)
        result = creation_guide_action(story, notes, data)
        assert result["control"]["version"] == 1
        assert creation_guide_action(story, notes, data) == result
        assert latest_creation_suggestion(story, sid, read_creation_guide(story, notes, sid)) is None
        assert not story.list_chapters()
    finally:
        await service.shutdown()
