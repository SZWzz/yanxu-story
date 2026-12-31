"""Continuation must never restore a staging grant forbidden by the current author."""

import asyncio
from dataclasses import replace

import pytest

from backend.agent_child_policy import CHILD_PROFILE_READONLY, CHILD_PROFILE_STAGED
from backend.agent_child_scope import build_scope_fact
from backend.agent_core.messages import get_current_tools
from backend.agent_core.types import StopReason, TextContent, ToolResultMessage
from backend.agent_service import AgentService
from backend.agent_tool_schemas import SendSubagentMessageArgs
from backend.agent_tools import ToolRejected, build_story_tool_registry
from tests.agent_core.loop_helpers import assistant, tool_call
from tests.agent_runtime.test_child_step_b_lifecycle import _make_author_context, _seed_env, _seed_turn
from tests.core_script import CoreScript


def _call(call_id, tool, **args):
    return assistant(tool_call(call_id, tool, args), stop=StopReason.TOOL_USE)


class _StagingScript(CoreScript):
    previous = ""

    def _next_message(self, ctx):
        declared = {t.name for t in get_current_tools(ctx.messages)}
        seen = {m.tool_call_id for m in ctx.messages if isinstance(m, ToolResultMessage)}
        if "request_tool_capabilities" in declared:
            if not self.previous and "start" not in seen:
                return _call("start", "delegate_staged_task", instruction="分析角色并准备提案",
                             tools=["stage_entity_change", "read_chapter"], budget=5)
            if self.previous and "cont" not in seen:
                if self.continue_tool not in declared and "discover" not in seen:
                    return _call("discover", "request_tool_capabilities", groups=["agent.delegation"])
                key = "message" if self.continue_tool == "send_subagent_message" else "instruction"
                return _call("cont", self.continue_tool, child_run_id=self.previous, wait=True,
                             budget=5, **{key: "复核上一轮的分析"})
        else:
            # Attempt the old tool even when it is no longer advertised.
            cid = "p2" if self.previous else "p1"
            if cid not in seen:
                self.child_tools = declared
                return _call(cid, "stage_entity_change", action="create", kind="character",
                             name="陈灯" if self.previous else "关歌", summary="年轻的见习守塔人")
        return assistant(TextContent(text="结束"))


@pytest.mark.parametrize(("tool", "policy", "can_stage"), [
    ("continue_child_run", "no_write", False),
    ("send_subagent_message", "no_candidate", False),
    ("continue_child_run", "candidate_only", True),
])
def test_continuation_uses_the_current_author_limit(tmp_path, tool, policy, can_stage):
    script = _StagingScript()
    script.continue_tool = tool
    story, journal, _, notes = _seed_env(tmp_path)
    service = AgentService(lambda _: story, lambda _: notes, tool_routing_mode="routed",
                           stream_fn_factory=lambda **kwargs: script, heartbeat_interval=0.05)
    session = service.create_session("alpha", authorization_mode="auto")["id"]

    async def submit(prompt, **context):
        result = await service.submit_message("alpha", session, request_id=prompt,
                                              content=prompt, context={"scope": "author", **context})
        for _ in range(500):
            turn = journal.get_turn(result.turn["id"])
            if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                assert turn["status"] == "succeeded", turn["error_code"]
                child, = journal.list_child_runs(turn["id"])
                assert child["status"] == "succeeded"
                return child
            await asyncio.sleep(0.02)
        pytest.fail("parent did not settle")

    async def drive():
        first = await submit("起草第一章开篇草稿并整理陈灯的角色设定提案")
        assert len(story.list_proposals(status="pending")) == 1
        script.previous = first["child_run_id"]
        if policy == "no_write":
            return first, await submit("只读，不要写入。帮我复核上一轮子代理的分析。")
        return first, await submit("帮我复核上一轮子代理的分析。", write_policy=policy)

    first, row = asyncio.run(drive())
    assert len(story.list_proposals(status="pending")) == (2 if can_stage else 1)
    assert not story.list_commits()
    assert set(row["tools"]) <= set(first["tools"])
    assert script.child_tools == set(row["tools"]) | set(row["dependency_tools"])
    assert "read_chapter" in script.child_tools
    assert ("stage_entity_change" in script.child_tools) is can_stage
    assert ("stage_entity_change" in row["tools"]) is can_stage
    assert ("stage_entity_change" in row["dropped_tools"]) is not can_stage
    assert row["profile"] == (CHILD_PROFILE_STAGED if can_stage else CHILD_PROFILE_READONLY)


def _legacy_child(tmp_path, script, *, tools=("read_chapter", "stage_entity_change")):
    story, journal, service, notes = _seed_env(tmp_path, stream_fn_factory=lambda **kw: script)
    session, turn, attempt = _seed_turn(journal, scope_context={
        "scope": "author", "_agent_tool_exposure_manifest": {"author_constraints": ["no_write"]},
    })
    journal.register_child_run(
        child_run_id="old", parent_turn_id=turn["id"], parent_attempt_id=attempt["id"],
        parent_run_id=attempt["run_id"], parent_task_id=turn["id"], spawn_identity="old-spawn",
        call_id="cont", instruction="复核人物资料", profile=CHILD_PROFILE_STAGED,
        tools=tools, budget_reserved=5,
        scope_fact=build_scope_fact({"scope": "author"}),
    )
    return story, journal, service, _make_author_context(story, journal, notes, session, turn, attempt)


def test_recover_old_staged_row_rechecks_persisted_parent_limit(tmp_path):
    script = _StagingScript()
    story, journal, service, _ = _legacy_child(tmp_path, script)
    asyncio.run(service.run_pending_child_runs("alpha"))
    assert journal.get_child_run("old")["status"] == "succeeded"
    assert story.list_proposals(status="pending") == []
    assert script.child_tools == {"read_chapter"}


@pytest.mark.parametrize("can_stage", [True, False])
def test_restricted_turn_can_only_steer_background_children_with_readonly_grants(tmp_path, can_stage):
    tools = ["read_chapter", "stage_entity_change"] if can_stage else ["read_chapter"]
    _, journal, service, ctx = _legacy_child(tmp_path, _StagingScript(), tools=tools)
    registry = build_story_tool_registry()
    delegator = service._child_delegator_for_run(
        project_id="alpha", session_id=ctx.session_id, store=journal,
        context=ctx, registry=registry, settings={}, provider="fixture",
    )
    send = registry.get("send_subagent_message").handler
    ctx = replace(ctx, child_delegator=delegator,
                  context_snapshot={"tool_exposure_manifest": {"author_constraints": ["no_write"]}})
    args = SendSubagentMessageArgs(child_run_id="old", message="复核人物资料")
    if can_stage:
        with pytest.raises(ToolRejected, match="author_constraint"):
            asyncio.run(send(ctx, args))
        assert journal.consume_child_messages("old") == []
    else:
        assert asyncio.run(send(ctx, args))["status"] == "delivered"
