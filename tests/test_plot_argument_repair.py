"""Plot payload compatibility and the bounded pre-save correction window."""

import asyncio
import json

import pytest
from pydantic import ValidationError

from backend.agent_core.types import AssistantMessage, StopReason, ToolCall, ToolResultMessage
from backend.agent_runtime.runner import _is_budget_refused_result
from backend.agent_service import AgentService
from backend.agent_tool_contracts import validate_tool_arguments
from backend.agent_tool_outcomes import ToolArgsInvalid
from backend.agent_tool_schemas import ProposePlotPatchArgs, StagePlotGraphArgs
from backend.agent_tools import AgentLoopCircuitOpen, ToolLoopGuard, build_story_tool_registry
from backend.story_plot import PlotService
from backend.story_plot_rules import MAX_BYTES, empty_plot
from core_script import CoreScript
from test_agent_plot_tools import context
from test_story_plot import blueprint


def graph():
    content = empty_plot()
    content["nodes"].append({"id": "n1", "title": "涨潮"})
    content["routes"][0]["node_ids"].append("n1")
    return content


def test_legacy_snapshot_decodes_one_json_object_without_changing_raw_arguments():
    legacy = {"schema_version": 1, **graph()}
    encoded = json.dumps(legacy, ensure_ascii=False)
    for raw in (legacy, encoded):
        args = {"content": raw}
        definition = build_story_tool_registry().get("stage_plot_graph")
        parsed = validate_tool_arguments(definition, args)
        assert parsed.content == graph()
        assert not parsed.scenes
        assert args["content"] == raw
    assert legacy["schema_version"] == 1


@pytest.mark.parametrize("value", [2, "1", 1.0, True, None])
def test_compatibility_recognizes_only_integer_version_one(value):
    with pytest.raises(ValidationError, match="schema_version"):
        StagePlotGraphArgs(content={"schema_version": value, **graph()})


def test_json_snapshot_refuses_duplicate_keys_invalid_numbers_deep_or_non_object_values():
    raw = json.dumps(graph())
    for value in (
        json.dumps(raw),
        raw.replace('"id": "n1"', '"id": "n9", "id": "n1"'),
        raw.replace('"id": "n1"', '"id": NaN'),
        raw.replace('"id": "n1"', '"id": 1e9999'),
        "[" * 2000 + "]" * 2000,
        "[{}]",
        "null",
        " " * MAX_BYTES + raw,
    ):
        with pytest.raises(ValidationError, match="content"):
            StagePlotGraphArgs(content=value)


def test_snapshot_diagnostics_report_missing_extra_size_and_route_field():
    with pytest.raises(ValidationError) as exc:
        StagePlotGraphArgs(content={"nodes": [], "routes": [], "edges_v2": []})
    message = str(exc.value)
    assert "缺少" in message and "edges" in message and "selected_route_id" in message
    assert "多余" in message and "edges_v2" in message
    assert "plot-graph-schema.md" in message
    over = graph()
    over["nodes"][0]["notes"] = "涨" * (MAX_BYTES // 3 + 1)
    with pytest.raises(ValidationError, match="192 KiB"):
        StagePlotGraphArgs(content=over)
    unsupported = graph()
    unsupported["routes"][0]["notes"] = "保留此创意"
    with pytest.raises(ValidationError, match=r"routes\[0\].*notes"):
        StagePlotGraphArgs(content=unsupported)
    assert unsupported["routes"][0]["notes"] == "保留此创意"


def test_snapshot_shape_names_the_record_and_never_relaxes_authority_fields():
    for key, row in (("nodes", {"id": "n", "confirmed": True}), ("edges", {"id": "e"}), ("routes", "r")):
        with pytest.raises(ValidationError, match=rf"{key}\[0\]"):
            StagePlotGraphArgs(content={**graph(), key: [row]})
    with pytest.raises(ValidationError, match="session_id"):
        StagePlotGraphArgs(content=json.dumps({**graph(), "session_id": "other"}))


def test_scene_batches_check_the_aggregate_utf8_budget_before_assembly():
    scene = dict.fromkeys(("title", "action", "outcome", "goal", "notes"), "涨" * 4096)
    with pytest.raises(ValidationError, match="192 KiB"):
        StagePlotGraphArgs(scenes=[scene] * 4)


def test_scene_batches_and_full_snapshots_are_exclusive_and_keep_cas():
    scenes = [{"title": "涨潮", "action": "推船", "outcome": "赶上渡轮"}]
    stage = StagePlotGraphArgs(scenes=scenes)
    assert stage.scenes == scenes
    assert not stage.content
    next_batch = StagePlotGraphArgs(scenes=scenes, graph_id="g", expected_revision=1)
    assert next_batch.expected_revision == 1
    for values in (
        {},
        {"scenes": []},
        {"scenes": None, "content": graph()},
        {"scenes": scenes, "content": None},
        {"scenes": scenes, "content": graph()},
        {"scenes": scenes * 5},
        {"scenes": scenes, "graph_id": "g"},
        {"scenes": scenes, "expected_revision": 1},
        {"scenes": scenes, "graph_id": "g", "expected_revision": 1, "chapter_id": "c"},
        {"scenes": [{"action": "推船"}]},
    ):
        with pytest.raises(ValidationError):
            StagePlotGraphArgs(**values)
    patch = {"graph_id": "g", "expected_revision": 1, "reason": "补充细节"}
    with pytest.raises(ValidationError):
        ProposePlotPatchArgs(**patch, scenes=scenes)
    assert ProposePlotPatchArgs(**patch, content=graph()).content == graph()


def test_plot_declaration_requires_exactly_one_payload_and_keeps_patch_complete():
    stage = StagePlotGraphArgs.model_json_schema()
    assert stage["oneOf"] == [{"required": ["scenes"]}, {"required": ["content"]}]
    assert stage["additionalProperties"] is False
    assert stage["properties"]["scenes"]["maxItems"] == 4
    assert stage["properties"]["scenes"]["minItems"] == 1
    assert stage["properties"]["content"]["type"] == "object"
    patch = ProposePlotPatchArgs.model_json_schema()
    assert "content" in patch["required"]
    assert "scenes" not in patch["properties"]


def observe(guard, idx, error, *, tool="stage_plot_graph"):
    call = {"type": "toolCall", "id": "c", "name": tool, "arguments": {"content": {"nodes": [idx]}}}
    result = {"tool_call_id": "c", "tool_name": tool, "is_error": bool(error), "content": error or "ok"}
    guard.observe_batch({"content": [call]}, [result])


def test_changing_plot_structure_gets_one_extra_correction_then_stops():
    guard = ToolLoopGuard()
    definition = build_story_tool_registry().get("stage_plot_graph")
    with pytest.raises(ToolArgsInvalid) as exc:
        validate_tool_arguments(definition, {"content": {"nodes": []}})
    observe(guard, 1, str(exc.value))
    observe(guard, 2, "plot_invalid: routes[0] 多余字段 notes")
    observe(guard, 3, "plot_invalid: 连线缺少可用端点")
    with pytest.raises(AgentLoopCircuitOpen):
        observe(guard, 4, "plot_invalid: 连线缺少可用端点")


def test_correction_is_once_per_run_even_after_a_success():
    guard = ToolLoopGuard()
    for idx in range(3):
        observe(guard, idx, "plot_invalid: routes 缺失")
    observe(guard, 3, None)
    observe(guard, 4, "plot_invalid: 场景格式")
    observe(guard, 5, "plot_invalid: 连线格式")
    with pytest.raises(AgentLoopCircuitOpen):
        observe(guard, 6, "plot_invalid: 路线格式")


@pytest.mark.parametrize(
    "tool,error",
    [
        ("stage_plot_graph", "plot_conflict: stale"),
        ("stage_plot_graph", "plot_not_found: hidden"),
        ("stage_plot_graph", "plot_phase: no write permission"),
        ("request_plot_confirmation", "plot_invalid: missing"),
        ("read_chapter", "plot_invalid: fake"),
    ],
)
def test_non_schema_failures_never_gain_a_plot_retry(tool, error):
    guard = ToolLoopGuard()
    observe(guard, 1, "plot_invalid: missing")
    observe(guard, 2, error, tool=tool)
    with pytest.raises(AgentLoopCircuitOpen):
        observe(guard, 3, "plot_invalid: bad edge")


def test_plot_retry_does_not_cover_duplicate_calls():
    guard = ToolLoopGuard()
    observe(guard, 1, "plot_invalid: missing")
    with pytest.raises(AgentLoopCircuitOpen) as exc:
        observe(guard, 1, "plot_invalid: missing")
    assert exc.value.reason == "duplicate_tool_call"


def test_bad_plot_fields_named_like_budget_signals_still_count_as_errors():
    guard = ToolLoopGuard()
    definition = build_story_tool_registry().get("stage_plot_graph")
    with pytest.raises(ToolArgsInvalid) as exc:
        validate_tool_arguments(definition, {"content": {**graph(), "budget_refused": True}})
    result = {"tool_name": "stage_plot_graph", "is_error": True, "content": str(exc.value)}
    assert not _is_budget_refused_result(result)
    assert _is_budget_refused_result({**result, "details": {"code": "budget_refused"}})
    assert _is_budget_refused_result({**result, "content": "budget_refused: 已达到上限"})
    observe(guard, 1, str(exc.value))
    with pytest.raises(AgentLoopCircuitOpen):
        observe(guard, 1, str(exc.value))


def test_harness_can_correct_three_distinct_shape_failures_and_stage_only_one_batch(tmp_path):
    ctx = context(tmp_path)
    chapter_id = ctx.context_snapshot["chapter_id"]
    blueprint(ctx.store, chapter_id)
    plots = PlotService(ctx.store, tmp_path)
    bad_route = graph()
    bad_route["routes"][0]["notes"] = "保留涨潮"
    batches = [
        {"content": json.dumps({"schema_version": 1, **bad_route})},
        {"content": {**graph(), "selected_route_id": "missing"}},
        {"scenes": [{"action": "涨潮"}]},
        {"scenes": [{"title": "涨潮", "action": "推船"}]},
    ]

    class CorrectingStream(CoreScript):
        def _next_message(self, context):
            n = len(self.calls) - 2
            if n < 0:
                return AssistantMessage(
                    content=[ToolCall(id="read", name="read_blueprint", arguments={"scope_key": f"chapter:{chapter_id}"})],
                    stop_reason=StopReason.TOOL_USE,
                )
            if n in (len(batches), len(batches) + 1):
                [saved] = plots.list_graphs(chapter_id)
                args = {"graph_id": saved["id"]}
                tool = "validate_plot_graph"
                if n > len(batches):
                    tool = "request_plot_confirmation"
                    args["expected_revision"] = saved["revision"]
                return AssistantMessage(
                    content=[ToolCall(id=f"check-{n}", name=tool, arguments=args)],
                    stop_reason=StopReason.TOOL_USE,
                )
            if n > len(batches):
                return super()._next_message(context)
            return AssistantMessage(
                content=[ToolCall(id=f"batch-{n}", name="stage_plot_graph", arguments=batches[n])],
                stop_reason=StopReason.TOOL_USE,
            )

    stream = CorrectingStream(output_text="已暂存一场。")
    service = AgentService(lambda _: ctx.store, lambda _: tmp_path, stream_fn_factory=lambda **_: stream)
    sid = service.create_session("alpha", chapter_id=chapter_id, context={"scope": "author"})["id"]

    async def run():
        prompt = "续写本章"
        plan = {"scope": "author", "workflow": "continue_chapter", "query": prompt}
        preview = service.preview_context("alpha", sid, context=plan)
        plan.update(context_preparation_id=preview["preparation_id"], context_fingerprint=preview["fingerprint"])
        await service.submit_message("alpha", sid, request_id="plan", content=prompt, context=plan)
        async with asyncio.timeout(10):
            while True:
                turns = service.timeline("alpha", sid)["turns"]
                if turns and turns[-1]["status"] not in ("queued", "running"):
                    return turns[-1]
                await asyncio.sleep(0.01)

    turn = asyncio.run(run())
    assert turn["status"] == "succeeded", turn.get("error_message")
    feedback = [
        m for m in stream.calls[-1].messages if isinstance(m, ToolResultMessage) and m.tool_name == "stage_plot_graph"
    ]
    assert [m.is_error for m in feedback] == [True, True, True, False]
    assert "notes" in feedback[0].content[0].text
    assert "plot_invalid" in feedback[1].content[0].text
    assert "title" in feedback[2].content[0].text
    [saved] = plots.list_graphs(chapter_id)
    assert saved["revision"] == 2 and saved["status"] == "review"
    assert plots.get(saved["id"])["nodes"][0]["title"] == "涨潮"
