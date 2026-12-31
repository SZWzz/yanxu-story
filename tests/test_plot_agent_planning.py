"""Run a real planning turn against a scripted stream; verify durable event order."""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.agent_core.types import AssistantMessage, StopReason, ToolCall
from backend.agent_service import AgentService
from backend.story_plot import PlotService
from backend.story_state import StoryStateStore
from core_script import CoreScript
from test_story_plot import blueprint, graph_content


class PlotStream(CoreScript):
    def __init__(self, chapter_id, plots, adopted):
        super().__init__(output_text="禁止展示的模型草稿")
        self.chapter_id = chapter_id
        self.plots = plots
        self.adopted = adopted
        self.undeclared = []

    def _next_message(self, context):
        n = len(self.calls)
        scope = f"chapter:{self.chapter_id}"
        bp = self.plots.store.blueprint_service()
        if not self.adopted and n > 2:
            n -= 1
        if n == 1:
            tool, args = "read_blueprint", {"scope_key": scope}
        elif not self.adopted and len(self.calls) == 2:
            target = bp.current(scope)["target_ref"]
            tool, args = (
                "stage_blueprint_proposal",
                {
                    "scope_key": scope,
                    "content": {"kind": "chapter", "title": "第一章", "purpose": "渡口寻人"},
                    "expected_current_hash": target["current_content_hash"],
                    "expected_adopted_revision_id": target["adopted_revision_id"],
                    "expected_book_revision_id": target["book_revision_id"],
                },
            )
        elif n == 2:
            graph = graph_content()
            graph["nodes"] = graph["nodes"][:2]
            graph["routes"][0]["node_ids"] = ["n1", "n2"]
            tool, args = "stage_plot_graph", {"content": graph}
            if not self.adopted:
                args["blueprint_draft_id"] = bp.drafts(scope)["items"][0]["id"]
        elif 3 <= n <= 5:
            item = self.plots.list_graphs(self.chapter_id)[0]
            args = {"graph_id": item["id"]}
            if n == 3:
                tool = "stage_plot_graph"
                args.update(expected_revision=item["revision"], content=graph_content())
            elif n == 4:
                tool = "validate_plot_graph"
            else:
                tool = "request_plot_confirmation"
                args.update(expected_revision=item["revision"])
        else:
            return super()._next_message(context)
        if tool not in {d.name for msg in context.messages for d in getattr(msg, "tools_added", ()) or ()}:
            self.undeclared.append(tool)
        return AssistantMessage(
            content=[ToolCall(id=f"step-{len(self.calls)}", name=tool, arguments=args)],
            stop_reason=StopReason.TOOL_USE,
        )


@pytest.mark.parametrize("routing_mode,adopted", [("shadow", True), ("routed", True), ("routed", False)])
def test_plot_plan_publishes_only_durable_batches_and_frees_the_queue(tmp_path, monkeypatch, routing_mode, adopted):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    path = tmp_path / "1.md"
    path.write_text("渡船靠岸。", encoding="utf-8")
    chapter_id = store.create_chapter(note_path="1.md", title="第一章")["id"]
    if adopted:
        blueprint(store, chapter_id)
    plots = PlotService(store, tmp_path)
    stream = PlotStream(chapter_id, plots, adopted)
    service = AgentService(
        lambda _: store,
        lambda _: tmp_path,
        stream_fn_factory=lambda **_: stream,
        tool_routing_mode=routing_mode,
    )
    session = service.create_session("alpha", chapter_id=chapter_id, context={"scope": "author"})
    sid = session["id"]
    observed = []
    append = service._append

    def observe(*args, **kwargs):
        if kwargs.get("event_type", "").startswith("plot_"):
            payload = kwargs["payload"]
            graph = plots.get(payload["graph_id"])
            observed.append((kwargs["event_type"], payload["revision"], graph["revision"], graph["status"]))
        return append(*args, **kwargs)

    monkeypatch.setattr(service, "_append", observe)

    async def run():
        prompt = "续写本章"
        context = {"scope": "author", "workflow": "continue_chapter", "query": prompt}
        preview = service.preview_context("alpha", sid, context=context)
        context.update(context_preparation_id=preview["preparation_id"], context_fingerprint=preview["fingerprint"])
        await service.submit_message("alpha", sid, request_id="plan", content=prompt, context=context)
        for _ in range(600):
            turns = service.timeline("alpha", sid)["turns"]
            if turns and turns[-1]["status"] not in ("queued", "running"):
                return turns[-1]
            await asyncio.sleep(0.01)
        raise AssertionError("No terminal planning turn")

    turn = asyncio.run(run())
    events = service._store("alpha").list_events(sid)
    assert not stream.undeclared, stream.undeclared
    assert turn["status"] == "succeeded", [(e["type"], str(e["payload"])[:400]) for e in events[-8:]]
    assert observed == [
        ("plot_build_started", 1, 1, "building"),
        ("plot_batch_saved", 2, 2, "building"),
        ("plot_review_required", 3, 3, "review"),
    ]
    assert [e["type"] for e in events if e["type"].startswith("plot_")] == [e[0] for e in observed]
    plan = next(e["payload"] for e in events if e["type"] == "execution_plan")
    assert "剧情图" in str(plan["steps"]) and "ask_story_direction" not in str(plan["steps"])
    graph = plots.get(plots.list_graphs(chapter_id)[0]["id"])
    assert graph["source"]["kind"] == ("adopted" if adopted else "proposal")
    if not adopted:
        assert not store.blueprint_service().current(f"chapter:{chapter_id}")["adopted_revision_id"]
    assert "禁止展示的模型草稿" not in json.dumps(events, ensure_ascii=False)
    assert not service.list_artifacts("alpha", sid)["artifacts"]
    assert path.read_text(encoding="utf-8") == "渡船靠岸。"
