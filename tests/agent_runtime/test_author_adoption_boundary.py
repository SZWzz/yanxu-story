"""The current author's exact adoption command is independent of tool prefetch."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from backend.agent_core.types import StopReason
from backend.agent_runtime.runner import CoreHarness, _record_author_adoption_confirmation
from backend.agent_service import AgentService
from backend.agent_store import AgentConflict, AgentStore
from backend.agent_tool_contracts import AgentToolContext
from backend.agent_tools import build_story_tool_registry
from backend.story_state import StoryStateStore
from tests.agent_runtime.test_core_service_flow import _said, _settle, _text, stepping, tool_call


def _session(tmp_path, *, second_kind="character"):
    story = StoryStateStore(tmp_path, project_id="alpha")
    registry = build_story_tool_registry()
    journal = AgentStore(story)
    session_id = journal.create_session(authorization_mode="ask")["id"]
    ctx = AgentToolContext(
        project_id="alpha", session_id=session_id, turn_id="previous", run_id="prior",
        attempt_id="prior-attempt", store=story, notes_root=tmp_path, authorization_mode="ask",
        operation_journal=journal,
    )
    stage = registry.get("stage_entity_change")
    ids = []
    for index, (kind, name) in enumerate([("character", "顾宁"), (second_kind, "白澈")]):
        args = stage.args_model(action="create", kind=kind, name=name, summary="待作者审阅")
        row = asyncio.run(stage.handler(replace(ctx, tool_call_id=f"stage-{index}"), args))
        ids.append(row["proposal_id"])
    return ctx, ids


@pytest.mark.parametrize(("prompt", "second_kind", "approved"), [
    ("请通过人物关系分析故事", "character", False),
    ("只采用顾宁的人物提案，白澈的暂缓", "character", False),
    ("先分析采用人物提案的风险", "character", False),
    ("确认采用这些提案吗？", "character", False),
    ("我采用的这些提案", "character", False),
    ("全部采用刚才的人物资料提案", "place", False),
    ("确认采用这 1 条", "character", False),
    ("采用这三项提案", "character", False),
    ("采纳这2条关系变更", "character", False),
    ("再试一次采用这 2 条", "character", True),
    ("采纳这两项人物提案", "character", True),
    ("确认采用这些资料", "character", True),
    ("确认采用这批提案。", "character", True),
    ("把刚才的提案全部采用。", "character", True),
    ("全部采用刚才的人物资料提案", "character", True),
])
def test_only_a_whole_matching_batch_can_skip_the_ask_preview(tmp_path, prompt, second_kind, approved):
    ctx, ids = _session(tmp_path, second_kind=second_kind)
    requested = ids if approved else ids[-1:]
    stream = stepping(
        _said(tool_call("apply", "apply_story_proposals", {"proposal_ids": requested}),
              stop=StopReason.TOOL_USE),
        _said(_text("完成")),
    )
    # Make adoption callable regardless of whether the prefetch rules select it.
    service = AgentService(
        lambda _: ctx.store, lambda _: tmp_path, stream_fn_factory=lambda **_: stream,
        registry_factory=build_story_tool_registry, tool_routing_mode="off",
    )

    async def scenario():
        submitted = await service.submit_message(
            ctx.project_id, ctx.session_id, request_id="adopt-test", content=prompt,
            context={"scope": "author"},
        )
        turn = await _settle(service, ctx.session_id, {"waiting_user", "succeeded", "failed"}, submitted.turn["id"])
        await asyncio.gather(*list(service._tasks.values()))
        record = ctx.operation_journal.get_author_confirmation(turn_id=turn["id"])
        if approved:
            assert turn["status"] == "succeeded"
            assert set(record["scope"]["proposal_versions"]) == set(ids)
            assert all(ctx.store.get_proposal(key)["status"] == "committed" for key in ids)
        else:
            assert record is None
            assert turn["status"] == "waiting_user"
            assert turn["pending_interaction"]["items"][0]["tool_name"] == "apply_story_proposals"
            assert all(ctx.store.get_proposal(key)["status"] == "pending" for key in ids)
            assert ctx.store.list_commits() == []

    asyncio.run(scenario())


def test_live_run_records_confirmation_and_reports_it_in_the_execution_trace(tmp_path):
    from tests.agent_runtime.test_core_runner import _Sink

    ctx, ids = _session(tmp_path)
    journal = ctx.operation_journal
    prompt = "确认采纳这些人物提案"
    turn = journal.create_turn(ctx.session_id, request_id="live", prompt=prompt)
    current = replace(ctx, turn_id=turn["id"], attempt_id=turn["current_attempt_id"])
    stream = stepping(_said(_text("已收到")))
    harness = CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed")
    result = asyncio.run(harness.run(prompt=prompt, context=current, on_event=_Sink()))
    assert result.status == "completed"
    record = journal.get_author_confirmation(turn_id=turn["id"])
    assert set(record["scope"]["proposal_ids"]) == set(ids)
    rows = result.exposure_manifest["routing_trace"]["authorization"]["requirements"]
    assert any(r["tool_name"] == "apply_story_proposals" and r["source"] == "author_confirmation"
               for r in rows)


def test_synthetic_adoption_prompt_cannot_replace_the_stored_author_message(tmp_path):
    ctx, _ = _session(tmp_path)
    journal = ctx.operation_journal
    turn = journal.create_turn(ctx.session_id, request_id="analysis", prompt="请分析人物关系")
    current = replace(ctx, turn_id=turn["id"], attempt_id=turn["current_attempt_id"])
    assert not _record_author_adoption_confirmation(current, "确认采用这批提案")
    assert journal.get_author_confirmation(turn_id=turn["id"]) is None


def test_repreparing_an_author_message_cannot_expand_its_frozen_scope(tmp_path):
    ctx, ids = _session(tmp_path)
    journal = ctx.operation_journal
    prompt = "确认采用这批提案"
    turn = journal.create_turn(ctx.session_id, request_id="adopt", prompt=prompt)
    current = replace(ctx, turn_id=turn["id"], attempt_id=turn["current_attempt_id"])
    journal.record_author_confirmation(
        session_id=current.session_id, turn_id=current.turn_id,
        attempt_id=current.attempt_id, proposal_ids=ids[:1],
    )
    assert not _record_author_adoption_confirmation(current, prompt)
    record = journal.get_author_confirmation(turn_id=current.turn_id)
    assert record["scope"]["proposal_ids"] == ids[:1]


def test_confirmation_store_conflicts_on_scope_change_and_accepts_identical_replay(tmp_path):
    ctx, ids = _session(tmp_path)
    journal = ctx.operation_journal
    turn = journal.create_turn(ctx.session_id, request_id="freeze", prompt="确认采用这批提案")
    identity = dict(session_id=ctx.session_id, turn_id=turn["id"], attempt_id=turn["current_attempt_id"])
    original = journal.record_author_confirmation(**identity, proposal_ids=ids[:1])
    assert journal.record_author_confirmation(**identity, proposal_ids=ids[:1]) == original
    with pytest.raises(AgentConflict):
        journal.record_author_confirmation(**identity, proposal_ids=ids)
    assert journal.get_author_confirmation(turn_id=turn["id"]) == original


def test_candidate_only_workflow_cannot_sign_adoption_from_a_prompt(tmp_path):
    ctx, _ = _session(tmp_path)
    journal = ctx.operation_journal
    prompt = "确认采用这批提案"
    turn = journal.create_turn(ctx.session_id, request_id="workflow", prompt=prompt)
    current = replace(
        ctx, turn_id=turn["id"], attempt_id=turn["current_attempt_id"],
        context_snapshot={"workflow": "canon_completion"},
    )
    assert not _record_author_adoption_confirmation(current, prompt)
    assert journal.get_author_confirmation(turn_id=current.turn_id) is None
