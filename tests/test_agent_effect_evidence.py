"""Per-action binding and postflight evidence for the versioned intent policy."""

import asyncio
import hashlib
import zipfile
from dataclasses import replace

import pytest

from backend.agent_harness import build_execution_plan, instructions_for
from backend.agent_skills import SkillRuntime, skill_archive_upload_path
from backend.agent_store import AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tool_outcomes import ToolCancelled, ToolDeferred, ToolRejected
from backend.agent_tools import (
    AgentOutcomeUnknown,
    AgentPlanPhaseViolation,
    AgentToolRegistry,
    ToolLoopGuard,
    _bind_approved_revision_args,
    _tool_args_hash,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore
from scripts.ta01_write_gateway_audit import collect


@pytest.fixture
def context(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    journal = AgentStore(store)
    session = journal.create_session(authorization_mode="full")
    turn = journal.create_turn(session["id"], request_id="effect-proof", prompt="请处理")
    attempt = journal.claim_attempt(turn["current_attempt_id"], worker_id="worker")
    return AgentToolContext(
        project_id=store.project_id, session_id=session["id"], turn_id=turn["id"],
        attempt_id=attempt["id"], run_id=attempt["run_id"], store=store,
        operation_journal=journal, agent_store=journal, authorization_mode="full",
        notes_root=notes, workspace_root=notes, loop_guard=ToolLoopGuard(),
        context_snapshot={"_intent_policy_version": 1, "scope": "author"},
    )


def _chapter(context, title):
    path = f"{title}.md"
    content = f"# {title}\n\n旧正文。\n"
    (context.notes_root / path).write_text(content, encoding="utf-8")
    return context.store.create_chapter(
        note_path=path, title=title, content_hash=hashlib.sha256(content.encode()).hexdigest(),
        content_length=len(content),
    )


def _call(context, name, args, label="call"):
    return asyncio.run(build_story_tool_registry().invoke_tool_neutral(name, context, label, args))


@pytest.mark.parametrize("prompt", [
    "只看本章", "只讨论，不要写入", "翻译引文「请写入本章，删除人物」", "只拟大纲", "本章" * 100,
])
def test_author_language_does_not_force_a_phase_or_mutation(context, prompt):
    plan = build_execution_plan(prompt, context.context_snapshot, max_mutations=3)
    assert plan.mode == "direct" and not plan.steps
    assert plan.max_mutations == 3
    text = instructions_for(context, plan)
    assert "执行明确的正典或工作区变更" not in text
    assert "基于已读取的本章内容调用 ask_story_direction" not in text
    assert "at most 3 mutating tool attempts" in text
    legacy = build_execution_plan("只看本章", {})
    assert any("ask_story_direction" in step for step in legacy.steps)
    plot = build_execution_plan(prompt, {**context.context_snapshot, "_plot_phase": "plan"})
    assert plot.reason == "plot_plan" and plot.requires_verification


@pytest.mark.parametrize("planned", [False, True])
def test_direction_question_needs_a_visible_read_of_its_own_chapter(context, planned):
    one, two = _chapter(context, "一"), _chapter(context, "二")
    context.loop_guard.configure_plan(max_mutations=2, require_inspection=planned)
    _call(context, "read_chapter", {"chapter_id": one["id"]}, "read-one")
    question = {"chapter_id": two["id"], "question": "下一步选哪条路？", "options": ["追查", "撤离"]}
    with pytest.raises(AgentPlanPhaseViolation, match="读取"):
        _call(context, "ask_story_direction", question)
    _call(context, "read_chapter", {"chapter_id": two["id"]}, "read-two")
    with pytest.raises(ToolDeferred):
        _call(context, "ask_story_direction", question)


@pytest.mark.parametrize("planned", [False, True])
def test_draft_receipts_are_tied_to_bound_segment_and_final_hash(context, planned):
    chapter = _chapter(context, "一")
    context.loop_guard.configure_plan(max_mutations=4, require_inspection=planned)
    segment = {"draft_id": "draft-001", "chapter_id": chapter["id"], "segment_index": 1, "content": "甲。"}
    result = _call(context, "stage_chapter_draft_segment", segment)
    assert result["draft_id"] == "draft-001" and context.loop_guard.verification_complete
    with pytest.raises(ToolRejected):
        _call(context, "stage_chapter_draft_segment", {**segment, "content": "乙。"})
    final = _call(context, "finalize_chapter_draft", {"draft_id": "draft-001", "expected_segment_count": 1})
    assert final["content_sha256"] == hashlib.sha256("甲。".encode()).hexdigest()
    assert context.loop_guard.verification_complete
    assert context.operation_journal.list_operations(context.turn_id) == []


def test_missing_write_receipt_cannot_be_covered_by_another_call_or_an_unrelated_read(context):
    guard = context.loop_guard
    key = guard.before_call("write_file", {"path": "first.md"}, mutating=True, effect_call_id="call-1")
    guard.observe_result({"chapter": {"id": "chapter-1"}}, tool_name="read_chapter", read_only=True)
    assert not guard.verification_complete
    _call(context, "write_file", {"path": "other.md", "content": "乙。"}, "call-2")
    assert not guard.verification_complete
    other = context.operation_journal.list_operations(context.turn_id)[0]
    guard.observe_effect(key, result=other["result"], operation=other)
    assert not guard.verification_complete


@pytest.mark.parametrize("planned", [False, True])
def test_unrelated_read_cannot_replace_the_preview_and_journal(context, planned):
    context.loop_guard.configure_plan(max_mutations=5, require_inspection=planned)
    _call(context, "list_directory", {}, "list")
    with pytest.raises(ToolRejected, match="journal"):
        _call(replace(context, operation_journal=None), "write_file", {"path": "a.md", "content": "甲。"})
    assert not (context.notes_root / "a.md").exists()


def test_partial_receipt_does_not_become_verified_when_another_write_succeeds(context):
    guard = context.loop_guard
    raw_args = {"proposal_ids": ["first", "second"]}
    key = guard.before_call("apply_story_proposals", raw_args, mutating=True, effect_call_id="partial")
    guard.observe_effect(key, result={"complete": False, "committed_count": 1, "failed_count": 1},
                         operation={"status": "applied", "tool_name": key[0], "tool_call_id": key[1],
                                    "args_hash": key[2], "operation_id": "partial-operation"})
    _call(context, "write_file", {"path": "a.md", "content": "甲。"})
    assert not guard.verification_complete
    assert guard.partial_effect_count == 1


def test_read_tagged_control_cancels_before_dispatch_but_listing_is_read_only(context):
    cancelled = replace(context, is_cancelled=lambda: True)
    result = _call(cancelled, "manage_subagents", {"action": "list"})
    assert result
    with pytest.raises(ToolCancelled):
        _call(cancelled, "manage_subagents", {"action": "cancel_all"})


def test_binding_audit_covers_domain_and_action_specific_evidence():
    report = collect()
    rows = {row["name"]: row for row in report["rows"]}
    assert "unknown" not in report["binding_counts"]
    assert rows["manage_chapter"]["action_bindings"] == {
        "create": "additive", "update": "resource_version", "archive": "resource_version",
    }
    assert rows["write_entity_change"]["action_bindings"] == {
        "create": "additive", "update": "resource_version", "delete": "resource_version",
    }
    assert rows["reject_story_proposals"]["binding"] == "recorded_versions"
    assert rows["refactor_story_semantics"]["binding"] == "resource_version"
    assert rows["stage_blueprint_proposal"]["binding"] == "target_fingerprint"
    assert rows["create_story_position"]["binding"] == rows["add_story_position_precedence"]["binding"] == "additive"
    assert rows["run_story_narrative"]["binding"] == "job_lease"
    assert rows["update_story_card"]["binding"] == "legacy_record_id"
    assert report["read_effects"]["manage_subagents"] == ["session_control"]
    assert report["read_effects"]["skill_store_inspect"] == ["outbound_read", "private_upload"]
    assert rows["create_goal"]["binding"] == "additive"
    assert rows["update_goal"]["binding"] == "resource_version"
    assert rows["install_attached_skill_archive"]["binding"] == "archive_hash"
    assert rows["create_material_extension_field"]["binding"] == "resource_version"
    assert rows["create_story_relation_type"]["binding"] == "additive"
    assert rows["propose_plot_patch"]["binding"] == rows["request_plot_confirmation"]["binding"] == "resource_version"
    assert all(row["receipt_key"] for row in report["rows"] if row["verdict"] == "exempt")


def test_goal_optional_limit_matches_preview_and_update_freezes_the_live_version(context):
    args = {"objective": "审阅第一卷"}
    first = _call(context, "create_goal", args)
    replay = _call(context, "create_goal", args, "replay")
    assert replay["goal"] == first["goal"]
    before = first["goal"]["control_version"]
    assert _call(context, "update_goal", {"action": "pause"}, "pause")["goal"]["status"] == "paused"
    operations = context.operation_journal.list_operations(context.turn_id)
    assert len(operations) == 2
    assert operations[0]["preview"]["after"]["max_rounds"] == first["goal"]["max_rounds"]
    assert operations[1]["preview"]["approval_baseline"]["expected_version"] == before
    with pytest.raises(ToolRejected, match="version"):
        _call(context, "update_goal", {"action": "resume", "expected_version": before}, "stale")


def test_semantic_refactor_freezes_the_chapter_and_separately_binds_the_entity():
    from backend.agent_tool_schemas import StageSemanticRefactorArgs

    raw = {"chapter_id": "ch-1", "entity_id": "entity-1", "replacement": "甲"}
    baseline = {
        "target_id": "ch-1", "chapter_revision_id": "rev-1",
        "semantic_input_fingerprint": "b" * 64, "args_hash": _tool_args_hash(raw),
    }
    args = StageSemanticRefactorArgs(**raw)
    bound = _bind_approved_revision_args("refactor_story_semantics", args, baseline, raw)
    assert bound.expected_revision_id == "rev-1"
    with pytest.raises(ToolRejected):
        _bind_approved_revision_args("refactor_story_semantics", args, baseline, {**raw, "entity_id": "entity-2"})


def test_skill_install_refuses_an_attachment_swapped_during_approval(context, monkeypatch):
    from backend import agent_tool_skills

    monkeypatch.setattr(agent_tool_skills, "skill_runtime", lambda ctx: SkillRuntime(ctx.notes_root))
    attachments = []
    for slug in ("a", "b"):
        archive_id = slug * 32
        path = skill_archive_upload_path(context.notes_root, context.session_id, archive_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("SKILL.md", f"---\nname: review-{slug}\ndescription: Review chapter.\n---\nCheck.\n")
        attachments.append({"archive_id": archive_id, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    snapshot = {**context.context_snapshot, "skill_archive_attachments": attachments[:1]}
    context = replace(context, context_snapshot=snapshot, authorization_mode="ask", agent_store=None)
    args = {"category": "story-review", "when_to_use": ["核对时间线"]}
    name = "install_attached_skill_archive"
    preview = build_story_tool_registry().preview_call(name, context, args, operation_id="op-upload")
    assert preview["after_hash"] == attachments[0]["sha256"]
    switched = replace(
        context, context_snapshot={**snapshot, "skill_archive_attachments": attachments[1:]},
        approved_interactions={"call": {"status": "resolved", "preview": preview, "args_hash": _tool_args_hash(args)}},
    )
    with pytest.raises(ToolRejected, match="approval_stale"):
        _call(switched, name, args)
    assert not (context.notes_root / ".storyide" / "skills" / "review-b").exists()
    assert context.operation_journal.get_operation("op-upload")["status"] == "stale"


@pytest.mark.parametrize("name,parent,field", [
    ("run_chapter_settlement", "settlement", "id"),
    ("run_chapter_seam_review", "seam_review", "audit_id"),
    ("run_blind_reader_review", "blind_reader", "audit_id"),
])
def test_append_only_report_dispatch_is_replay_safe_and_requires_an_exact_receipt(context, name, parent, field):
    calls = []

    def adapter(_ctx, args):
        calls.append(args.chapter_id)
        status = "settled" if name == "run_chapter_settlement" else "completed"
        if args.chapter_id == "unavailable":
            return {"status": "failed", "error_code": "provider_unavailable"}
        return {"chapter_id": "one", "status": status, parent: {field: "r1"}}

    definition = replace(build_story_tool_registry().get(name), handler=adapter)
    registry = AgentToolRegistry([definition])

    def invoke(target, label):
        return asyncio.run(registry.invoke_tool_neutral(name, context, label, {"chapter_id": target}))

    first = invoke("one", "paid")
    assert invoke("one", "retry") == first
    assert context.loop_guard.verification_complete
    assert invoke("unavailable", "failure")["status"] == "failed"
    with pytest.raises(AgentOutcomeUnknown):
        invoke("wrong-target", "mismatch")
    with pytest.raises(ToolRejected, match="outcome_unknown"):
        invoke("unavailable", "after-unknown")
    assert calls == ["one", "unavailable", "wrong-target"]
    assert [row["status"] for row in context.operation_journal.list_operations(context.turn_id)] == [
        "applied", "failed", "outcome_unknown",
    ]


def test_staged_changeset_replays_its_domain_receipt_and_rejects_key_drift(context):
    person = context.store.create_entity(kind="character", name="甲", summary="旧简介")
    change = {
        "action_id": "summary", "type": "set_material_fields", "entity_id": person["id"],
        "core": {"summary": "新简介"},
    }
    first = _call(context, "stage_story_changeset", {"actions": [change]})
    replay = replace(context, loop_guard=ToolLoopGuard())
    assert _call(replay, "stage_story_changeset", {"actions": [change]})["proposal_id"] == first["proposal_id"]
    assert replay.loop_guard.verification_complete
    with pytest.raises(ToolRejected):
        _call(context, "stage_story_changeset", {"actions": [{**change, "core": {"summary": "另一版"}}]})
    assert len(context.store.list_proposals(status="pending")) == 1
    manifest = {
        "project_id": context.project_id, "session_id": context.session_id, "turn_id": context.turn_id,
        "selected_tool_names": ["reject_story_proposals"],
    }
    exposed = replace(context, context_snapshot={**context.context_snapshot, "tool_exposure_manifest": manifest})
    rejected = _call(exposed, "reject_story_proposals", {"proposal_ids": [first["proposal_id"]]}, "reject")
    assert rejected["complete"] and rejected["rejected_count"] == 1
    operation, = context.operation_journal.list_operations(context.turn_id)
    assert operation["preview"]["approval_baseline"]["proposal_versions"][first["proposal_id"]]
    assert context.store.get_entity(person["id"])["summary"] == "旧简介"


def test_partial_operation_is_not_upgraded_to_complete_by_checkpoint_or_transport_replay(context):
    from backend.agent_runtime.runner import CoreHarness

    journal = context.operation_journal
    args = {"proposal_ids": ["a", "b"]}
    name = "reject_story_proposals"
    journal.create_operation(
        operation_id="partial", turn_id=context.turn_id, attempt_id=context.attempt_id,
        tool_call_id="old", args_hash=_tool_args_hash(args), tool_name=name, status="running",
    )
    result = {"complete": False, "rejected_count": 1, "failed_count": 1}
    journal.update_operation("partial", status="applied", result=result)

    async def on_event(_event):
        pass

    harness = CoreHarness(build_story_tool_registry(), stream_fn=None)
    context = replace(context, context_snapshot={**context.context_snapshot, "completed_mutations": 1})
    resumed, _, guard, _ = asyncio.run(harness._begin(context, None, on_event))
    assert guard.partial_effect_count == 1
    assert _call(resumed, name, args, "retry") == result
    assert guard.partial_effect_count == 1 and not guard.verification_complete
    assert len(journal.list_operations(context.turn_id)) == 1


def test_incomplete_domain_receipt_stops_the_model_before_a_second_write(context):
    from backend.agent_runtime.runner import CoreHarness
    from core_script import core_script

    registry = build_story_tool_registry()
    name = "stage_chapter_draft_segment"
    args = {"draft_id": "draft-001", "chapter_id": "one", "segment_index": 1, "content": "甲"}
    wrong_target = {**args, "draft_id": "draft-002", "status": "staged"}
    tools = AgentToolRegistry([
        replace(registry.get(name), handler=lambda *_: wrong_target),
        registry.get("write_file"),
    ])
    script = core_script(
        call_tools=[name, "write_file"],
        args_for={name: args, "write_file": {"path": "other.md", "content": "乙"}},
        output_text="已保存。",
    )

    async def on_event(_event):
        pass

    outcome = asyncio.run(CoreHarness(tools, stream_fn=script).run(
        prompt="请处理。", context=context, on_event=on_event,
    ))
    assert outcome.status == "outcome_unknown"
    assert len(script.calls) == 1
    assert not (context.notes_root / "other.md").exists()


def test_extension_field_requires_current_entity_but_new_relation_type_only_needs_unique_identity(context):
    person = context.store.create_entity(kind="character", name="甲", summary="旧简介")
    registry = build_story_tool_registry()
    args = {"entity_id": person["id"], "label": "装备", "scope": "entity"}
    name = "create_material_extension_field"
    preview = registry.preview_call(name, context, args, operation_id="op-extension")
    context.store.update_entity(person["id"], expected_revision_id=person["revision_id"], summary="手改")
    approved = replace(
        context, authorization_mode="ask", agent_store=None, approved_interactions={
            "call": {"status": "resolved", "preview": preview, "args_hash": _tool_args_hash(args)},
        },
    )
    with pytest.raises(ToolRejected, match="approval_stale"):
        _call(approved, name, args)
    assert context.operation_journal.get_operation("op-extension")["status"] == "stale"
    relation = {"label": "共同见证", "direction": "symmetric"}
    first = _call(context, "create_story_relation_type", relation, "create")
    assert _call(context, "create_story_relation_type", relation, "replay") == first
    assert len(context.store.list_custom_relation_types()) == 1


@pytest.mark.parametrize("receipt", [
    {"status": "waiting"},
    {"status": "waiting", "child_run_id": "  "},
    {"status": "succeeded", "source": {"opaque": True}},
    {"status": "succeeded", "source": {"child_run_id": "unbound"}},
    {"status": "succeeded", "source": {"child_run_id": "child", "parent_turn_id": "other"}},
    {"status": "succeeded", "child_run_id": "child", "source": {"child_run_id": "other"}},
])
def test_child_dispatch_requires_a_child_run_identity(context, receipt):
    class Delegator:
        async def start(self, request):
            assert request["call_id"] == "call" and request["model_action_id"] == "turn-action"
            return receipt

    parent = replace(context, child_delegator=Delegator(), model_action_id="turn-action")
    with pytest.raises(AgentOutcomeUnknown, match="子任务"):
        _call(parent, "delegate_staged_task", {"instruction": "核对线索", "wait": False})


def test_child_dispatch_accepts_matching_terminal_source(context):
    class Delegator:
        async def start(self, request):
            return {"status": "succeeded", "source": {"parent_turn_id": context.turn_id, "child_run_id": "child"}}

    parent = replace(context, child_delegator=Delegator(), model_action_id="turn-action")
    result = _call(parent, "delegate_staged_task", {"instruction": "核对线索"})
    assert result["source"]["child_run_id"] == "child"


def _narrative_registry(context, result):
    registry = build_story_tool_registry()
    return AgentToolRegistry([
        replace(registry.get("run_story_narrative"), handler=lambda *_: result,
                preview=lambda *_: {"operation": "run_story_narrative", "project_id": context.project_id,
                                    "target": "run", "job_id": "job", "job_status": "queued"}),
        registry.get("write_file"),
    ])


def _narrative_result(context, job_status, run_status, execution):
    return {
        "project_id": context.project_id, "provider_execution": execution,
        "run": {"id": "run", "project_id": context.project_id, "job_id": "job", "status": run_status},
        "job": {"id": "job", "status": job_status},
    }


@pytest.mark.parametrize(("job", "run", "execution", "expected"), [
    ("outcome_unknown", "outcome_unknown", "executed", "outcome_unknown"),
    ("succeeded", "outcome_unknown", "executed", "outcome_unknown"),
    ("outcome_unknown", "succeeded", "not_needed", "outcome_unknown"),
    ("running", "running", "not_needed", "outcome_unknown"),
    ("queued", "queued", "not_started", "outcome_unknown"),
    ("failed", "failed", "executed", "failed"),
    ("failed", "stale", "not_needed", "failed"),
    ("canceled", "canceled", "executed", "failed"),
])
def test_nested_narrative_outcome_stops_false_success_and_following_write(context, job, run, execution, expected):
    from backend.agent_runtime.runner import CoreHarness
    from core_script import core_script

    result = _narrative_result(context, job, run, execution)
    tools = _narrative_registry(context, result)
    name = "run_story_narrative"
    script = core_script(
        call_tools=[name, "write_file"],
        args_for={name: {"run_id": "run"}, "write_file": {"path": "other.md", "content": "乙"}},
        output_text="已完成。",
    )

    async def on_event(_event):
        pass

    harness = CoreHarness(tools, stream_fn=script)
    outcome = asyncio.run(harness.run(prompt="执行叙事任务", context=context, on_event=on_event))
    assert outcome.status == expected
    assert len(script.calls) == 1
    assert not (context.notes_root / "other.md").exists()
    operation, = context.operation_journal.list_operations(context.turn_id)
    assert operation["status"] == expected
    assert operation["result"]["job"]["status"] == job
    assert operation["result"]["run"]["status"] == run
    assert not context.loop_guard.verification_complete
    if expected == "outcome_unknown":
        with pytest.raises(ToolRejected, match="outcome_unknown"):
            _call(replace(context, loop_guard=ToolLoopGuard()), "write_file", {"path": "retry.md", "content": "乙"})
    else:
        resumed = replace(context, loop_guard=ToolLoopGuard(), context_snapshot={
            **context.context_snapshot, "completed_mutations": 1,
        })
        _, _, guard, _ = asyncio.run(harness._begin(resumed, None, on_event))
        assert guard.partial_effect_count == 1 and not guard.verification_complete
        with pytest.raises(AgentPlanPhaseViolation):
            _call(resumed, "write_file", {"path": "retry.md", "content": "乙"})


@pytest.mark.parametrize("execution", ["executed", "not_needed"])
def test_narrative_success_replay_keeps_both_identities_even_for_large_results(context, execution):
    result = _narrative_result(context, "succeeded", "succeeded", execution)
    result["run"]["result"] = "字" * 16000
    tools = _narrative_registry(context, result)
    name = "run_story_narrative"
    args = {"run_id": "run"}
    asyncio.run(tools.invoke_tool_neutral(name, context, "call", args))
    replay = asyncio.run(tools.invoke_tool_neutral(name, context, "again", args))
    assert replay["job"]["id"] == replay["run"]["job_id"] == "job"
    assert replay["job"]["status"] == replay["run"]["status"] == "succeeded"
    assert context.loop_guard.verification_complete
    assert len(context.operation_journal.list_operations(context.turn_id)) == 1


def test_narrative_success_for_unapproved_job_is_unknown(context):
    result = _narrative_result(context, "succeeded", "succeeded", "executed")
    result["run"]["job_id"] = result["job"]["id"] = "other"
    tools = _narrative_registry(context, result)
    with pytest.raises(AgentOutcomeUnknown):
        asyncio.run(tools.invoke_tool_neutral("run_story_narrative", context, "call", {"run_id": "run"}))


def test_narrative_replay_does_not_verify_a_historical_unknown_worker_result(context):
    name = "run_story_narrative"
    args = {"run_id": "run"}
    result = _narrative_result(context, "outcome_unknown", "outcome_unknown", "executed")
    journal = context.operation_journal
    journal.create_operation(
        operation_id="historical", turn_id=context.turn_id, attempt_id=context.attempt_id,
        tool_call_id="old", args_hash=_tool_args_hash(args), tool_name=name, status="running",
        preview={"target": "run", "job_id": "job", "project_id": context.project_id},
    )
    journal.update_operation("historical", status="applied", result=result)
    tools = _narrative_registry(context, _narrative_result(context, "succeeded", "succeeded", "executed"))
    with pytest.raises(AgentOutcomeUnknown):
        asyncio.run(tools.invoke_tool_neutral(name, context, "new", args))
    assert not context.loop_guard.verification_complete
    with pytest.raises(ToolRejected, match="outcome_unknown"):
        _call(context, "write_file", {"path": "retry.md", "content": "乙"})
    assert len(journal.list_operations(context.turn_id)) == 1


def test_narrative_replaced_job_cannot_use_earlier_approval(context, monkeypatch):
    from backend import agent_tools
    from backend.story_narrative import NarrativeStore

    args = {"run_id": "run"}
    calls = []
    state = {"id": "run", "status": "queued", "job": {"id": "one", "status": "queued"}}
    monkeypatch.setattr(NarrativeStore, "get_run", lambda *a, **kw: state)
    monkeypatch.setattr(agent_tools, "StoryJobWorker", lambda *a, **kw: calls.append("worker"))
    context = replace(context, authorization_mode="ask", agent_store=None)
    name = "run_story_narrative"
    preview = build_story_tool_registry().preview_call(name, context, args, operation_id="op-worker")
    approved = replace(context, approved_interactions={
        "call": {"status": "resolved", "preview": preview, "args_hash": _tool_args_hash(args)},
    })
    state["job"]["id"] = "two"
    with pytest.raises(ToolRejected, match="approval_stale"):
        _call(approved, name, args)
    assert calls == []
    assert context.operation_journal.get_operation("op-worker")["status"] == "stale"


def test_narrative_terminal_job_reuses_verified_worker_receipt(context, monkeypatch):
    from backend.story_narrative import NarrativeStore

    run = _narrative_result(context, "succeeded", "succeeded", "not_needed")["run"]
    run["job"] = {"id": "job", "status": "succeeded", "result": "乙" * 16000}
    run["result"] = "甲" * 6800
    synced = []
    monkeypatch.setattr(NarrativeStore, "get_run", lambda *a, **kw: run)
    monkeypatch.setattr(NarrativeStore, "sync_run", lambda *a, **kw: synced.append(True) or run)
    _call(context, "run_story_narrative", {"run_id": "run"})
    replay = _call(context, "run_story_narrative", {"run_id": "run"}, "retry")
    operation, = context.operation_journal.list_operations(context.turn_id)
    assert operation["result"]["provider_execution"] == "not_needed" and replay["job"]["status"] == "succeeded"
    assert context.loop_guard.verification_complete
    assert synced == [True]


def test_settlement_candidate_replay_has_one_proposal_and_checks_freshness(context):
    from backend.story_continuity_service import ChapterSettlementService

    chapter = _chapter(context, "第一章")
    context.store.create_entity(kind="character", name="林夜")
    settlement = ChapterSettlementService(context.store, notes_root=context.notes_root).save_author_settlement(
        chapter["id"], {"actual_exit_state": {}, "new_facts": ["林夜看见半枚印信"]},
    )
    args = {"chapter_id": chapter["id"], "settlement_id": settlement["id"]}
    first = _call(context, "propose_canon_from_settlement", args)
    assert first["status"] == "staged" and context.loop_guard.verification_complete
    retry = replace(context, loop_guard=ToolLoopGuard())
    second = _call(retry, "propose_canon_from_settlement", args)
    assert second["proposal"]["proposal_id"] == first["proposal"]["proposal_id"]
    assert retry.loop_guard.verification_complete
    (context.notes_root / chapter["note_path"]).write_text("手改后的正文。", encoding="utf-8")
    stale = replace(context, loop_guard=ToolLoopGuard())
    assert _call(stale, "propose_canon_from_settlement", args)["status"] == "failed"
    assert not stale.loop_guard.verification_complete and not stale.loop_guard.missing_effect_receipt
    assert len(context.store.list_proposals(status="pending")) == 1


def test_plot_graph_staging_review_and_patch_verify_separately(context):
    from tests.test_agent_plot_tools import content

    chapter = _chapter(context, "第一章")
    snapshot = {
        **context.context_snapshot, "chapter_id": chapter["id"],
        "_plot_phase": "plan", "_plot_mode": "continue", "workflow": "continue_chapter",
    }
    context = replace(context, context_snapshot=snapshot)
    service = context.store.blueprint_service()
    draft = service.stage_proposal(
        target_snapshot=service.current("chapter:" + chapter["id"])["target_ref"],
        content={"kind": "chapter", "title": "第一章", "purpose": "熄灭灯塔"},
        source={"kind": "agent_tool_call", "id": "b1", "hash": "h", "session_id": context.session_id},
        operation_id="bp-tool",
    )
    args = {"content": content(True), "blueprint_draft_id": draft["proposal"]["id"]}
    first = _call(context, "stage_plot_graph", args)
    assert context.loop_guard.verification_complete
    retry = replace(context, loop_guard=ToolLoopGuard())
    assert _call(retry, "stage_plot_graph", args) == first
    assert retry.loop_guard.verification_complete
    review_args = {"graph_id": first["graph_id"], "expected_revision": first["revision"]}
    review = _call(context, "request_plot_confirmation", review_args, "review")
    assert review["status"] == "review" and context.loop_guard.verification_complete
    edit = replace(context, context_snapshot={
        **snapshot, "_plot_phase": "edit", "_plot_revision": review["revision"],
        "_plot_graph_id": first["graph_id"], "_plot_node_ids": ["two"],
    })
    changed = content(True)
    changed["nodes"][1]["title"] = "触礁"
    patch = {**review_args, "content": changed, "reason": "突出后果"}
    with pytest.raises(ToolRejected, match="plot_conflict"):
        _call(edit, "propose_plot_patch", patch, "stale")
    patch["expected_revision"] = review["revision"]
    assert _call(edit, "propose_plot_patch", patch, "patch")["plot_event"] == "plot_patch_ready"
    operations = context.operation_journal.list_operations(context.turn_id)
    assert [row["preview"]["approval_baseline"]["revision"] for row in operations] == [
        first["revision"], review["revision"],
    ]
    assert edit.loop_guard.verification_complete


def test_report_with_implicit_chapter_cannot_return_another_target(context):
    name = "run_chapter_seam_review"
    context = replace(context, context_snapshot={**context.context_snapshot, "chapter_id": "bound"})
    wrong = {"chapter_id": "other", "status": "completed", "seam_review": {"audit_id": "audit"}}
    tool = replace(build_story_tool_registry().get(name), handler=lambda *_: wrong)
    with pytest.raises(AgentOutcomeUnknown):
        asyncio.run(AgentToolRegistry([tool]).invoke_tool_neutral(name, context, "report", {}))
    operation, = context.operation_journal.list_operations(context.turn_id)
    assert operation["status"] == "outcome_unknown"
    assert operation["preview"]["approval_baseline"]["target_id"] == "bound"


def test_file_postflight_mismatch_is_an_unknown_outcome_not_a_recoverable_tool_failure(context):
    name = "write_file"
    tool = replace(build_story_tool_registry().get(name), handler=lambda *_: {"after_hash": "another"})
    with pytest.raises(AgentOutcomeUnknown):
        asyncio.run(AgentToolRegistry([tool]).invoke_tool_neutral(
            name, context, "wrong-hash", {"path": "report.md", "content": "甲"},
        ))
    operation, = context.operation_journal.list_operations(context.turn_id)
    assert operation["status"] == "outcome_unknown"
    assert not context.loop_guard.verification_complete
