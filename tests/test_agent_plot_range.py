"""Resolve chapter ranges once, then create at most one step queue per accepted turn."""

import asyncio
from types import SimpleNamespace

import pytest

from backend.agent_store import AgentConflict
from backend.story_plot import PlotService
from backend.story_plot_batch import PlotBatchService
from backend.story_state import StoryStateStore


def project(tmp_path, numbers, *, numbered_paths=False):
    store = StoryStateStore(tmp_path, project_id="alpha")
    store.create_project(project_id="alpha", name="甲")
    ids = []
    for i, number in enumerate(numbers):
        path = f"{number:04}.md" if numbered_paths else f"ch-{i}.md"
        (tmp_path / path).write_text("岸边。", encoding="utf-8")
        item = store.create_chapter(note_path=path, title=f"第{number}章 渡口")
        ids.append(item["id"])
    host = SimpleNamespace(store_provider=lambda _: store, notes_root_provider=lambda _: tmp_path)
    return host, PlotBatchService(PlotService(store)), ids


@pytest.mark.parametrize("prompt", ["帮我连写第 12 至 15 章", "从第十二章写到第十五章", "续写第12章到第15章正文"])
def test_range_resolves_in_manuscript_order_but_only_enqueues_after_admission(tmp_path, prompt):
    from backend.agent_plot_range import resolve_range, begin_range

    host, batches, ids = project(tmp_path, ["十一", "十二", 13, "十四", "十五", 16])
    ctx = {}
    assert resolve_range(host, "alpha", "s", None, prompt, ctx) == ids[1]
    assert ctx["_plot_range"] == ids[1:5]
    assert not batches.list_session("s")
    batch = begin_range(host, "alpha", "s", "turn", ctx)
    assert batch["mode"] == "step" and batch["current_chapter_id"] == ids[1]
    assert [item["chapter_id"] for item in batch["items"]] == ids[1:5]
    assert begin_range(host, "alpha", "s", "turn", ctx)["id"] == batch["id"]
    assert len(batches.list_session("s")) == 1


@pytest.mark.parametrize(
    "prompt",
    [
        "请分析第三章到第五章",
        "不要连写第3至5章",
        "连写第3到5章怎么操作？",
        "继续写第三章",
        "从第三章写到第五章的细纲",
        "解释‘连写第三至五章’这句话",
        "把“连写第三至五章”翻译成英文",
        "我之前让你连写第三至五章，现在只讨论设定。",
        "从第三章写到第五章，一共多少字？",
        "帮我分析从第三章写到第五章的过渡是否自然。",
        "请评价从第三章写到第五章的节奏。",
    ],
)
def test_other_tasks_do_not_create_a_queue(prompt):
    from backend.agent_plot_range import resolve_range, begin_range

    ctx = {}
    assert resolve_range(None, "alpha", "s", "", prompt, ctx) is None
    assert ctx == {}
    assert begin_range(None, "alpha", "s", "t", ctx) is None


@pytest.mark.parametrize(
    "numbers,prompt",
    [
        ([3, 5], "从第三章写到第五章"),
        ([3, 4, 4, 5], "连写第三至第五章"),
        ([3, 5, 4], "连写第三至第五章"),
        ([3, 4, 5], "连写第3至5章、第7至9章"),
        ([3, 4, 5], "连写第5至3章"),
        ([3, 4, 5], "连写第3至35章"),
        ([3, 4, 5], "连写三章"),
    ],
)
def test_non_unique_or_invalid_range_directs_the_author_to_the_queue(tmp_path, numbers, prompt):
    from backend.agent_plot_range import resolve_range

    host, batches, _ = project(tmp_path, numbers)
    ctx = {}
    with pytest.raises(AgentConflict, match="连写队列"):
        resolve_range(host, "alpha", "s", None, prompt, ctx)
    assert not batches.list_session("s") and "_plot_range" not in ctx


def test_bound_first_chapter_and_replay_after_cancel(tmp_path):
    from backend.agent_plot_range import resolve_range, begin_range

    host, batches, ids = project(tmp_path, [3, 4, 5])
    ctx = {}
    with pytest.raises(AgentConflict, match="连写队列"):
        resolve_range(host, "alpha", "s", ids[1], "从第三章写到第五章", ctx)
    assert resolve_range(host, "alpha", "s", ids[0], "从第三章写到第五章", ctx) == ids[0]
    first = begin_range(host, "alpha", "s", "t", ctx)
    batches.command(first["id"], "cancel", expected_revision=1, operation_id="stop")
    with pytest.raises(AgentConflict):
        begin_range(host, "alpha", "s", "t", ctx)
    assert [b["status"] for b in batches.list_session("s")] == ["canceled"]


def test_recovery_cannot_create_a_batch_for_a_different_target(tmp_path):
    from backend.agent_plot_range import begin_range

    host, batches, ids = project(tmp_path, [3, 4, 5])
    with pytest.raises(AgentConflict):
        begin_range(host, "alpha", "s", "t", {"_plot_range": ids, "chapter_id": ids[1]})
    assert not batches.list_session("s")


def test_real_unbound_turn_attaches_only_the_first_graph(tmp_path):
    from backend.agent_service import AgentService
    from test_plot_agent_planning import PlotStream
    from test_story_plot import blueprint

    host, batches, ids = project(tmp_path, [3, 4, 5], numbered_paths=True)
    blueprint(batches.store, ids[0])  # Adoption replaces the first title; the manuscript file still carries its number.
    stream = PlotStream(ids[0], batches.plots, True)
    service = AgentService(host.store_provider, host.notes_root_provider, stream_fn_factory=lambda **_: stream)
    session = service.create_session("alpha", context={"scope": "author"})
    sid = session["id"]

    async def run():
        prompt = "从第三章写到第五章"
        ctx = {"scope": "author", "query": prompt}
        preview = service.preview_context("alpha", sid, context=ctx)
        assert preview["chapter_id"] == ids[0] and not batches.list_session(sid)
        ctx.update(context_preparation_id=preview["preparation_id"], context_fingerprint=preview["fingerprint"])
        await service.submit_message("alpha", sid, request_id="range", content=prompt, context=ctx)
        for _ in range(600):
            turns = service.timeline("alpha", sid)["turns"]
            if turns and turns[-1]["status"] not in ("queued", "running"):
                return turns[-1]
            await asyncio.sleep(0.01)
        raise AssertionError("No terminal planning turn")

    turn = asyncio.run(run())
    assert turn["status"] == "succeeded", turn
    (batch,) = batches.list_session(sid)
    assert batch["mode"] == "step" and batch["current_chapter_id"] == ids[0]
    assert [item["status"] for item in batch["items"]] == ["review", "waiting", "waiting"]
    assert not service.list_artifacts("alpha", sid)["artifacts"]
