"""A question may narrow a turn. It cannot authorize a new write."""

import asyncio
from dataclasses import replace
import hashlib

import pytest

from backend.agent_core.messages import content_text
from backend.agent_service import AgentService
from backend.agent_runtime.runner import _record_author_adoption_confirmation
from backend.agent_tool_routing import analyze_agent_tool_routing
from backend.agent_tools import AgentToolRegistry, ToolRejected, _author_constraint_rejection, build_story_tool_registry
from backend.story_jobs import DurableJobService
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_author_adoption_boundary import _session
from tests.agent_runtime.test_core_service_flow import _settle
from tests.core_script import core_script
from tests.test_agent_audit_remediation import _context as narrative_context
from tests.test_agent_blueprint_tools import _proposal_args


@pytest.mark.parametrize(("policy", "answers", "count"), [
    ("", ["只讨论，不要写入"], 0),
    ("no_write", ["可以，保存为待审蓝图"], 0),
    ("", ["可以，保存为待审蓝图"], 1),
    ("", ["先别保存", "好"], 0),
    ("", ["不要建候选"], 0),
])
@pytest.mark.parametrize("selected", [False, True], ids=["compose", "selected"])
def test_resumed_blueprint_respects_all_answers_across_restarts(tmp_path, monkeypatch, policy, answers, count, selected):
    story = StoryStateStore(tmp_path, project_id="alpha")
    story.create_project(project_id="alpha", name="纸桥")
    blueprint = story.blueprint_service()
    args = _proposal_args(blueprint, "book", {"structure": "桥的两端分别讲述同一个夜晚。"})
    questions = ["ask_user_question"] * len(answers)
    scripts = iter([
        core_script(call_tools=questions[:i+1], args_for={"ask_user_question": {"question": f"继续第{i+1}步吗？"}})
        for i in range(len(answers))
    ] + [core_script(call_tools=[*questions, "stage_blueprint_proposal"],
                     args_for={"stage_blueprint_proposal": args}, output_text="测试完成")])

    def new_service():
        return AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: next(scripts))

    async def drive():
        service = new_service()
        session = service.create_session("alpha", authorization_mode="auto")["id"]
        request = {"scope": "author", **({"write_policy": policy} if policy else {})}
        prompt = "请生成全书蓝图"
        if selected:
            request["book_selection"] = {"sections": ["structure"], "character_ids": [], "base_revision_id": None}
            request["write_policy"] = policy or "candidate_only"
            prompt = "请拟定全书蓝图提案，只改我选中的设定，交给我审阅。"
        submitted = await service.submit_message(
            "alpha", session, request_id="plan", content=prompt, context=request,
        )
        turn = submitted.turn["id"]
        for answer in answers:
            pending = await _settle(service, session, {"waiting_user", "failed"}, turn)
            assert pending["status"] == "waiting_user", pending
            item, = pending["pending_interaction"]["items"]
            await asyncio.gather(*list(service._tasks.values()))
            if selected:
                monkeypatch.setenv("STORYIDE_BOOK_SETTINGS_DISABLED", "1")
            service = new_service()
            await service.resolve_interaction("alpha", session, turn, answer=answer,
                                              interaction_id=item["interaction_id"])
        result = await _settle(service, session, {"succeeded", "failed"}, turn)
        await asyncio.gather(*list(service._tasks.values()))
        assert result["status"] == "succeeded", result
        proposals = blueprint.drafts("book")["items"]
        assert len(proposals) == count
        if count and selected:
            assert proposals[0]["source"]["book_settings"]["sections"] == ["structure"]
        assert not story.list_commits()
        journal = service._store("alpha")
        assert journal.get_author_confirmation(turn_id=turn) is None
        if not policy and not count:
            saved = journal.get_turn(turn)
            first = next(row for row in journal.list_interactions(turn) if row["tool_call_id"] == "call-0")
            key = "no_candidate" if "候选" in answers[0] else "no_write"
            assert saved["context"]["_agent_answer_constraints"][key] == {
                "interaction_id": first["id"], "version": first["version"], "policy_version": 1,
            }
            assert "_agent_answer_constraints" not in journal.public_turn(saved)["context"]
            assert saved["context"]["_agent_tool_exposure_manifest"]["author_constraints"] == ["candidate_only"]
            assert not journal.list_operations(turn)
            await service.resolve_interaction("alpha", session, turn, answer=answers[0], interaction_id=first["id"])
            assert len(journal.list_interactions(turn)) == len(answers)

    asyncio.run(drive())


@pytest.mark.parametrize(("prompt", "expected"), [
    ("先别保存", "no_write"),
    ("只讨论，不要保存", "no_write"),
    pytest.param("前言" * 4000 + "。不要修改。" + "补充" * 4000, "no_write", id="long-prompt"),
    ("不要写正文，可以保存蓝图", "no_manuscript_write"),
    ("只更新人物资料，不动正文", "no_manuscript_write"),
    ("翻译「只讨论，不要写入」", ""),
    ("翻译《她说《先别保存》，不要写入。》", ""),
    ("请解释`不要修改`", ""),
])
def test_host_extracts_whole_message_boundaries(prompt, expected):
    limits = analyze_agent_tool_routing(prompt).author_constraints
    if expected:
        assert expected in limits
    else:
        assert not limits
    if expected == "no_manuscript_write":
        assert "no_write" not in limits and "candidate_only" not in limits


@pytest.mark.parametrize(("prompt", "limits"), [
    ("不要创建资料或正文", {"no_material_write", "no_manuscript_write"}),
    ("不要写正文、资料和蓝图", {"no_material_write", "no_manuscript_write", "no_blueprint_write"}),
    ("不要修改资料，可以更新正文", {"no_material_write"}),
    ("先别保存这个设定", {"no_material_write"}),
    ("不要改动人物资料", {"no_material_write"}),
    ("暂时不保存", {"no_write"}),
    ("只讨论，不要保存；先别写入；只看本章蓝图，不要修改", {"no_write"}),
    ("先别写入", {"no_write"}),
    ("只看本章蓝图，不要修改", {"no_write"}),
    ("请解读「不要创建资料或正文」", set()),
])
def test_compound_author_vetoes_stop_at_the_next_instruction(prompt, limits):
    assert set(analyze_agent_tool_routing(prompt).author_constraints) == limits


@pytest.mark.parametrize(("limit", "blocked", "allowed"), [
    ("no_manuscript_write", "stage_chapter_draft_segment", "stage_blueprint_proposal"),
    ("no_manuscript_write", "write_chapter", "write_entity_change"),
    ("no_material_write", "create_story_relation_type", "stage_chapter_draft_segment"),
    ("no_blueprint_write", "stage_blueprint_proposal", "stage_entity_change"),
    ("no_blueprint_write", "stage_style_profile", "stage_entity_change"),
])
def test_object_vetoes_leave_other_domains_alone(limit, blocked, allowed):
    registry = build_story_tool_registry()
    assert _author_constraint_rejection(registry.get(blocked), frozenset({limit}))
    assert not _author_constraint_rejection(registry.get(allowed), frozenset({limit}))


@pytest.mark.parametrize(("name", "kind", "limit", "allowed"), [
    ("create_story_narrative_run", "draft", "no_manuscript_write", False),
    ("create_story_narrative_run", "outline", "no_blueprint_write", False),
    ("create_story_narrative_run", "review", "no_manuscript_write", True),
    ("create_story_setting_run", "setting", "no_material_write", False),
    ("run_story_narrative", "draft", "no_manuscript_write", False),
    ("run_story_narrative", "draft", "no_material_write", True),
    ("run_story_narrative", "setting", "no_material_write", False),
    ("run_story_narrative", "setting", "no_manuscript_write", True),
    ("run_story_narrative", "missing", "no_manuscript_write", False),
])
def test_full_mode_checks_the_target_before_queuing_or_running_a_job(tmp_path, name, kind, limit, allowed):
    store, ctx, _, _, chapter = narrative_context(tmp_path)
    definition = build_story_tool_registry().get(name)
    args = {}
    if name == "create_story_narrative_run":
        args = {"chapter_id": chapter["id"], "kind": kind}
    elif name == "run_story_narrative":
        run_id = "missing"
        if kind != "missing":
            run_id = NarrativeStore(store, notes_root=tmp_path).create_run(
                chapter_id=None if kind == "setting" else chapter["id"], kind=kind,
            )["id"]
        args = {"run_id": run_id}

    calls = []

    async def observe_dispatch(context, validated):
        calls.append(validated)
        return {"dispatched": True}

    registry = AgentToolRegistry([replace(definition, handler=observe_dispatch)])
    current = replace(ctx, authorization_mode="full",
                      context_snapshot={"tool_exposure_manifest": {"author_constraints": [limit]}})
    call = registry.invoke_tool_neutral(name, current, "attempt", args)
    if allowed:
        asyncio.run(call)
    else:
        with pytest.raises(ToolRejected, match="author_constraint"):
            asyncio.run(call)
    assert len(calls) == int(allowed)


def test_pre_authorization_job_preview_is_read_only_even_if_the_job_changed(tmp_path):
    store, ctx, _, _, chapter = narrative_context(tmp_path)
    narrative = NarrativeStore(store, notes_root=tmp_path)
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft")
    DurableJobService(store).cancel(run["job"]["id"])
    preview = build_story_tool_registry().preview_call(
        "run_story_narrative", ctx, {"run_id": run["id"]}, operation_id="preview",
    )
    assert preview["job_status"] == "canceled"
    assert narrative.get_run(run["id"], sync_job=False)["status"] == "queued"


@pytest.mark.parametrize("snapshot", [
    {"kind": "planstep", "step_id": "s"},
    {"goal_id": "g", "goal_round": 1},
    {"_plot_phase": "draft"},
    {"_intent_source": "dispatch"},
    {"recovery_continuation": True},
])
def test_synthetic_turn_cannot_sign_an_adoption_even_if_prompt_matches(tmp_path, snapshot):
    ctx, _ = _session(tmp_path)
    journal = ctx.operation_journal
    prompt = "确认采用这批提案"
    turn = journal.create_turn(ctx.session_id, request_id="synthetic", prompt=prompt, context=snapshot)
    # Plan steps can construct a fresh runtime context with no source markers.
    current = replace(ctx, turn_id=turn["id"], attempt_id=turn["current_attempt_id"])
    assert not _record_author_adoption_confirmation(current, prompt)
    assert journal.get_author_confirmation(turn_id=turn["id"]) is None


def test_historical_confirmation_from_a_synthetic_turn_is_not_active_author_consent(tmp_path):
    ctx, ids = _session(tmp_path)
    journal = ctx.operation_journal
    turn = journal.create_turn(ctx.session_id, request_id="legacy", prompt="确认采用这批提案",
                               context={"kind": "planstep", "step_id": "step"})
    # Simulate a host version that already recorded the plan's generated text.
    journal.record_author_confirmation(session_id=ctx.session_id, turn_id=turn["id"],
                                       attempt_id=turn["current_attempt_id"], proposal_ids=ids)
    assert journal.get_author_confirmation(turn_id=turn["id"]) is None


@pytest.mark.parametrize("question_first", [True, False])
def test_same_batch_author_veto_precedes_an_already_approved_write(tmp_path, question_first):
    story = StoryStateStore(tmp_path, project_id="alpha")
    target = tmp_path / "out.md"
    target.write_text("旧稿", encoding="utf-8")
    args = {"path": "out.md", "content": "新稿", "mode": "replace",
            "expected_hash": hashlib.sha256(target.read_bytes()).hexdigest()}
    script = core_script(call_tools=["ask_user_question", "write_file"], output_text="讨论结束",
                         args_for={"ask_user_question": {"question": "继续吗？"}, "write_file": args})
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: script)

    async def drive():
        session = service.create_session("alpha", authorization_mode="ask")["id"]
        submission = await service.submit_message("alpha", session, request_id="mixed",
                                                    content="请修改文件 out.md", context={"scope": "author"})
        turn = submission.turn["id"]
        waiting = await _settle(service, session, {"waiting_user", "failed"}, turn)
        items = {item["kind"]: item for item in waiting["pending_interaction"]["items"]}
        decisions = {"question": {"answer": "不要修改"}, "approval": {"approved": True}}
        for kind in (list(decisions) if question_first else reversed(decisions)):
            await service.resolve_interaction("alpha", session, turn,
                                              interaction_id=items[kind]["interaction_id"], **decisions[kind])
        done = await _settle(service, session, {"succeeded", "failed"}, turn)
        assert done["status"] == "succeeded", done
        assert target.read_text(encoding="utf-8") == "旧稿"
        assert not service._store("alpha").list_operations(turn)
        write, = [m for m in script.calls[-1].messages if getattr(m, "tool_name", "") == "write_file"]
        assert write.is_error and "author_constraint_no_write" in content_text(write.content)
        events = service.timeline("alpha", session)["events"]
        assert any("author_constraint_no_write" in str(event["payload"]) for event in events)

    asyncio.run(drive())


def test_missing_question_checkpoint_does_not_drop_the_veto(tmp_path):
    story = StoryStateStore(tmp_path, project_id="alpha")
    ask = core_script(call_tools=["ask_user_question"], args_for={"ask_user_question": {"question": "继续吗？"}})
    save = core_script(call_tools=["stage_entity_change"], output_text="只讨论",
                       args_for={"stage_entity_change": {"kind": "character", "action": "create", "name": "阿秋"}})
    scripts = iter([ask, save])
    service = AgentService(lambda _: story, lambda _: tmp_path, stream_fn_factory=lambda **_: next(scripts),
                           tool_routing_mode="off")

    async def drive():
        session = service.create_session("alpha", authorization_mode="full")["id"]
        submission = await service.submit_message("alpha", session, request_id="lost", content="请整理人物候选")
        turn = submission.turn["id"]
        waiting = await _settle(service, session, {"waiting_user", "failed"}, turn)
        item, = waiting["pending_interaction"]["items"]
        with service._store("alpha")._connect() as connection:
            connection.execute("DELETE FROM agent_v2_checkpoints WHERE turn_id = ?", (turn,))
        await service.resolve_interaction("alpha", session, turn, interaction_id=item["interaction_id"],
                                          answer="先别保存")
        done = await _settle(service, session, {"succeeded", "failed"}, turn)
        assert done["status"] == "succeeded", done
        assert not story.list_proposals(status="pending")
        assert any("author_constraint_no_write" in content_text(msg.content) for msg in save.calls[-1].messages)

    asyncio.run(drive())


@pytest.mark.parametrize("session", [None, {}, "error"])
def test_live_mode_unavailable_cannot_inherit_a_stale_full_grant(tmp_path, session, monkeypatch):
    ctx, _ = _session(tmp_path)
    journal = ctx.operation_journal
    turn = journal.create_turn(ctx.session_id, request_id="mode", prompt="请创建人物")
    current = replace(ctx, turn_id=turn["id"], attempt_id=turn["current_attempt_id"],
                      authorization_mode="full", agent_store=journal, context_snapshot={"_intent_policy_version": 1})

    def read_session(session_id):
        if session == "error":
            raise RuntimeError("temporarily unavailable")
        return session

    monkeypatch.setattr(journal, "get_session", read_session)
    with pytest.raises(ToolRejected, match="authorization_unavailable"):
        asyncio.run(build_story_tool_registry().invoke_tool_neutral(
            "write_entity_change", current, "write", {"action": "create", "kind": "character", "name": "阿秋"},
        ))
    assert not journal.list_operations(turn["id"])
    assert not ctx.store.list_entities()


@pytest.mark.parametrize("source", ["legacy", "missing", "altered"])
def test_recovered_child_checks_parent_answers_even_with_stale_declarations(tmp_path, source):
    ctx, _ = _session(tmp_path)
    before = ctx.store.list_proposals(status="pending")
    journal = ctx.operation_journal
    turn = journal.create_turn(ctx.session_id, request_id="child", prompt="请整理人物候选")
    attempt = turn["current_attempt_id"]
    assert journal.claim_attempt(attempt, worker_id="worker")
    journal.persist_deferred_interaction(
        turn_id=turn["id"], attempt_id=attempt, result_history=[],
        pending={"kind": "question", "items": [{"tool_call_id": "ask", "tool_name": "ask_user_question"}]},
    )
    journal.resolve_interaction(
        turn_id=turn["id"], tool_call_id="ask", version=1, decision={"answer": "不要创建资料或正文"},
    )
    # Legacy contexts have no stored projection. A modern context also binds
    # each veto to its source, so the source may not disappear or conflict.
    with journal._connect() as connection:
        if source == "legacy":
            connection.execute("UPDATE agent_v2_turns SET context_json = '{}' WHERE id = ?", (turn["id"],))
        elif source == "missing":
            connection.execute("DELETE FROM agent_v2_interactions WHERE turn_id = ?", (turn["id"],))
        else:
            connection.execute(
                "UPDATE agent_v2_interactions SET decision_json = ? WHERE turn_id = ?",
                ('{"answer":"yes"}', turn["id"]),
            )
    child = replace(ctx, turn_id=turn["id"], authorization_mode="full", agent_store=journal,
                    context_snapshot={"_child_artifact_scope": {"child_run_id": "child"}})
    code = "author_constraint_no_material_write" if source == "legacy" else "author_constraint_unavailable"
    with pytest.raises(ToolRejected, match=code):
        asyncio.run(build_story_tool_registry().invoke_tool_neutral(
            "stage_entity_change", child, "stage", {"action": "create", "kind": "character", "name": "阿秋"},
        ))
    assert ctx.store.list_proposals(status="pending") == before
    assert not journal.list_operations(turn["id"])
