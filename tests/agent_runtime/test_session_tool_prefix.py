"""Tool order on the wire must outlive a turn, never its authorization."""

import json
from dataclasses import replace

import pytest

from backend.agent_core.messages import create_initial_system_message, get_current_tools
from backend.agent_core.types import AgentContext, Model, StopReason, ToolResultMessage, UserMessage
from backend.agent_runtime.provider import OpenAICompatStreamFn
from backend.agent_runtime.runner import CoreHarness
from backend.agent_runtime.tool_exposure import SessionToolCache, ToolExposureManifest
from backend.agent_tools import build_story_tool_registry
from tests.agent_runtime.test_core_runner import _Sink, _call, _said, _setup, _text, run, stepping


def _declarations(stream, index=0):
    transcript = stream.calls[index][1].messages
    payload = OpenAICompatStreamFn(
        base_url="http://localhost/v1", provider="openai", model_name="fixture"
    ).build_payload(Model(id="fixture"), transcript, {})
    return [tool.name for tool in get_current_tools(transcript)], payload["tools"]


def _next(context, number=2, **kwargs):
    return replace(
        context, turn_id=f"turn-{number}", attempt_id=f"attempt-{number}", run_id=f"run-{number}",
        operation_journal=None, **kwargs,
    )


def _turn(harness, context, prompt, history=()):
    stream = stepping(_said(_text("完成")))
    harness.stream_fn = stream
    outcome = run(harness.run(prompt=prompt, context=context, message_history=history, on_event=_Sink()))
    assert outcome.status == "completed"
    return *_declarations(stream), outcome.exposure_manifest


def test_routed_read_groups_keep_the_wire_prefix_over_multiple_turns(tmp_path):
    context = _setup(tmp_path)[-1]
    cache = SessionToolCache()

    def harness():
        return CoreHarness(
            build_story_tool_registry(), stream_fn=None, routing_mode="routed", session_tool_cache=cache
        )

    first, first_wire, _ = _turn(harness(), context, "读取第三章")
    assert "read_chapter" in first and "list_story_relationships" not in first
    history = [UserMessage(content="读取第三章")]
    second, second_wire, _ = _turn(harness(), _next(context), "查询林默到海港的关系", history)
    assert "list_story_relationships" in second
    assert second[:len(first)] == first
    assert second_wire[:len(first_wire)] == first_wire
    third, third_wire, manifest = _turn(harness(), _next(context, 3), "读取第三章", history)
    assert third == second
    assert third_wire == second_wire
    assert manifest["selected_tool_names"] == sorted(third)
    assert manifest["profile_ids"] == ["chapter_read"]


def test_all_five_read_task_switches_preserve_complete_wire_tool_prefixes(tmp_path):
    context = _setup(tmp_path)[-1]
    cache = SessionToolCache()
    history = []
    batches = []
    tasks = [
        ("读取第三章", "read_chapter"),
        ("查询林默到海港的关系", "list_story_relationships"),
        ("读取第三章", "read_chapter"),
        ("当前上下文", "get_current_context"),
        ("查看目标", "get_goal"),
        ("读取第三章", "read_chapter"),
    ]
    for number, (prompt, expected) in enumerate(tasks, start=1):
        harness = CoreHarness(
            build_story_tool_registry(), stream_fn=None, routing_mode="routed", session_tool_cache=cache
        )
        names, wire, _ = _turn(harness, _next(context, number), prompt, history)
        assert expected in names
        batches.append([json.dumps(item, ensure_ascii=False) for item in wire])
        history.extend((UserMessage(content=prompt), _said(_text("完成"))))
    # Compare complete schemas and descriptions, not just the tool names.
    assert [new[:len(old)] == old for old, new in zip(batches, batches[1:])] == [True] * 5


def test_related_read_operations_can_expand_without_rewriting_the_initial_family(tmp_path):
    context = _setup(tmp_path)[-1]
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    history, previous = [], []
    for n, (prompt, expected) in enumerate([
        ("读取人物资料", "get_material_schema"),
        ("查询林默到海港的关系", "list_story_relationships"),
        ("查询时间线", "query_story_state"),
        ("查看当前故事线", "list_story_threads"),
        ("读取当前章节蓝图", "read_blueprint"),
    ], 1):
        names, wire, _ = _turn(harness, _next(context, n), prompt, history)
        assert expected in names
        assert wire[:len(previous)] == previous, prompt
        previous = wire
        history.extend((UserMessage(content=prompt), _said(_text("完成"))))


def test_expansion_appends_on_wire_and_resume_reproduces_the_order(tmp_path):
    context = _setup(tmp_path)[-1]
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, first, manifest = run(harness._prepare_exposure(context, "读取第三章"))
    _, expanded, next_manifest, added, _ = harness._expand_exposure(exposed, manifest, ["story.context"])
    assert added and [t.name for t in expanded[:len(first)]] == [t.name for t in first]
    record = next_manifest.to_record()
    assert ToolExposureManifest.from_record(record).to_record() == record
    resumed = replace(context, context_snapshot={"_agent_tool_exposure_manifest": record})
    _, tools, _ = run(harness._prepare_exposure(resumed, "读取第三章"))
    assert [t.name for t in tools] == [t.name for t in expanded]
    with pytest.raises(ValueError, match="declaration_order"):
        ToolExposureManifest.from_record({**record, "declaration_order": [*record["declaration_order"], "run_bash"]})


def test_replayed_transcript_order_is_preserved_after_verified_dispatch(tmp_path):
    context = _setup(tmp_path)[-1]
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    exposed, tools, manifest = run(harness._prepare_exposure(context, "读取第三章"))
    actual = list(reversed(tools))
    transcript = AgentContext(messages=[create_initial_system_message("旧会话", actual)])
    state = {"manifest": manifest, "tool_context": exposed}
    run(harness._exposure_controller.verify_and_settle_stream_declarations(
        transcript, exposure_context=exposed, exposure_state=state, on_event=_Sink(),
    ))
    assert state["manifest"].declarations_fingerprint == manifest.declarations_fingerprint
    assert state["manifest"].declaration_order == tuple(t.name for t in actual)


@pytest.mark.parametrize(("group", "expected"), [
    ("story.context", "get_current_context"), ("story.blueprint", "read_blueprint"),
    ("workspace.read", "read_file"),
])
def test_live_expansion_reaches_the_following_turn_as_a_stable_prefix(tmp_path, group, expected):
    context = _setup(tmp_path)[-1]
    stream = stepping(
        _said(_call("discover", "request_tool_capabilities", {"groups": [group]}),
              stop=StopReason.TOOL_USE),
        _said(_text("完成")),
    )
    harness = CoreHarness(build_story_tool_registry(), stream_fn=stream, routing_mode="routed")
    outcome = run(harness.run(prompt="读取第三章", context=context, on_event=_Sink()))
    assert outcome.status == "completed"
    before, first_wire = _declarations(stream)
    expanded, second_wire = _declarations(stream, 1)
    assert expanded[:len(before)] == before and expected in expanded
    assert second_wire[:len(first_wire)] == first_wire
    after, after_wire, _ = _turn(harness, _next(context), "读取第三章", [UserMessage(content="读取第三章")])
    assert after == expanded
    assert after_wire == second_wire


@pytest.mark.parametrize("boundary", [
    "project", "session", "compaction", "visibility", "greeting", "empty_history", "authorization", "custom_agent",
    "pov", "reader_position", "story_position",
])
def test_retention_is_scoped_and_never_restores_a_hidden_group(tmp_path, boundary):
    context = _setup(tmp_path)[-1]
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    first, _, _ = _turn(harness, context, "读取第三章")
    assert "read_chapter" in first
    history = [UserMessage(content="读取第三章")]
    prompt = "查看目标"
    changes = {}
    if boundary == "project":
        changes["project_id"] = "beta"
    if boundary == "session":
        changes["session_id"] = "other"
    if boundary == "compaction":
        changes["context_snapshot"] = {"agent_compressed_context_version": 1}
    if boundary == "authorization":
        changes["authorization_mode"] = "auto"
    if boundary == "custom_agent":
        changes["context_snapshot"] = {"_custom_agent_id": "other"}
    if boundary in {"pov", "reader_position", "story_position"}:
        scope_change = {"scope": "pov", "viewer_entity_id": "other"} if boundary == "pov" else {
            f"{boundary}_id": "earlier"
        }
        changes["context_snapshot"] = {**context.context_snapshot, **scope_change}
    if boundary == "visibility":
        changes["allowed_tool_names"] = frozenset(
            d.name for d in harness.registry.visible_definitions() if d.name != "list_story_chapters"
        )
    if boundary == "greeting":
        prompt = "你好"
    if boundary == "empty_history":
        history = []
    second, _, _ = _turn(harness, _next(context, **changes), prompt, history)
    assert "read_chapter" not in second


def test_retention_discards_writes_and_rechecks_the_reader_slot(tmp_path):
    context = _setup(tmp_path)[-1]
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    first, _, _ = _turn(harness, context, "补充人物设定")
    assert "write_entity_change" in first
    second, _, manifest = _turn(harness, _next(context), "当前上下文", [UserMessage(content="补充人物设定")])
    assert "get_current_context" in second and "write_entity_change" not in second
    assert "materials.write" not in manifest["capability_ids"]
    third, _, _ = _turn(
        harness, _next(context, 3), "续写第三章，先预览另一个 POV 的上下文。", [UserMessage(content="当前上下文")],
    )
    assert "preview_story_context" in third and "get_current_context" not in third


def test_cache_does_not_retain_outbound_skill_store_access_as_a_local_read(tmp_path):
    context = _setup(tmp_path)[-1]
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    stream = stepping(_said(_call("search", "request_tool_capabilities", {"groups": ["skills.store"]}),
                            stop=StopReason.TOOL_USE), _said(_text("完成")))
    harness.stream_fn = stream
    result = run(harness.run(prompt="读取第三章", context=context, on_event=_Sink()))
    assert result.status == "completed" and "skill_store_search" in _declarations(stream, 1)[0]
    after, _, _ = _turn(harness, _next(context), "查看目标", [UserMessage(content="读取第三章")])
    assert "skill_store_search" not in after and "skill_store_inspect" not in after


def test_current_turn_budget_wins_over_warm_and_historical_discovery(tmp_path, monkeypatch):
    from backend.agent_runtime import tool_exposure_controller

    context = _setup(tmp_path)[-1]
    harness = CoreHarness(build_story_tool_registry(), stream_fn=None, routing_mode="routed")
    _turn(harness, context, "读取第三章")
    requested = "查看目标"
    _, current, baseline = run(harness._prepare_exposure(_next(context), requested))
    limit = baseline.schema_estimated_tokens
    monkeypatch.setattr(tool_exposure_controller, "declaration_budget_tokens", lambda _: limit)
    history = [
        UserMessage(content="读取第三章"),
        _said(_call("discover", "request_tool_capabilities", {"groups": ["story.context"]}),
              stop=StopReason.TOOL_USE),
        ToolResultMessage(tool_call_id="discover", tool_name="request_tool_capabilities", content=[_text("ok")]),
    ]
    _, tools, manifest = run(harness._prepare_exposure(
        _next(context, context_snapshot={"_tool_routing_retain_readonly": True}), requested, message_history=history,
    ))
    assert {tool.name for tool in tools} == {tool.name for tool in current}
    assert manifest.unavailable_capability_ids == ()
