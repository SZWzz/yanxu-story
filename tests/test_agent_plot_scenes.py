"""Host-assembled incremental plot batches use the ordinary candidate ledger."""

from dataclasses import replace

import pytest

from backend.agent_harness import instructions_for
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolRejected
from backend.story_plot import PlotService
from backend.story_state import StoryStateStore
from test_agent_plot_tools import context, invoke, start


def plan(tmp_path):
    ctx = context(tmp_path)
    ctx = replace(ctx, context_snapshot={**ctx.context_snapshot, "scope": "author"})
    args = start(ctx)
    return ctx, PlotService(ctx.store), {"blueprint_draft_id": args["blueprint_draft_id"]}


def test_agent_guidance_favors_scenes_and_receipts(tmp_path):
    guidance = instructions_for(context(tmp_path), None)
    assert all(x in guidance for x in ("scenes", "actors", "expected_revision", "reason", "plot-graph-schema.md"))
    assert "最新 expected_revision 和累计完整 content" not in guidance


def test_incremental_scenes_resolve_visible_names_and_replay_against_original_base(tmp_path):
    ctx, plots, first = plan(tmp_path)
    actor = ctx.store.create_entity(kind="character", name="阿兰")
    ctx.store.create_entity(kind="place", name="阿兰")
    thread = ctx.store.create_thread(title="船票")
    args = {
        **first,
        "scenes": [
            {"title": "退票", "actors": ["阿兰"], "thread": "船票", "action": "交还船票", "outcome": "留下签名"},
            {"title": "封锁", "reason": "签名暴露藏身地", "goal": "封锁渡口"},
        ],
    }
    initial = invoke("stage_plot_graph", ctx, args)
    assert initial == invoke("stage_plot_graph", ctx, args)
    assert initial["scene_count"] == 2 and initial["plot_event"] == "plot_build_started"
    gid = initial["graph_id"]
    v1 = plots.get(gid)
    a, b = initial["node_ids"]
    assert v1["nodes"][0]["actor_ids"] == [actor["id"]]
    assert v1["nodes"][0]["thread_id"] == thread["id"]
    assert v1["edges"][0] == {
        "id": v1["edges"][0]["id"],
        "from": a,
        "to": b,
        "kind": "cause",
        "reason": "签名暴露藏身地",
        "route_id": v1["selected_route_id"],
    }
    args = {
        "graph_id": gid,
        "expected_revision": 1,
        "scenes": [
            {"title": "夜行", "time_anchor": "入夜"},
            {"title": "船票重现", "from_scene": 1, "link": "echo", "reason": "退票留下的签名"},
        ],
    }
    result = invoke("stage_plot_graph", ctx, args, "add")
    assert invoke("stage_plot_graph", ctx, args, "add") == result
    assert result["revision"] == 2 and result["scene_count"] == 4
    assert result["plot_event"] == "plot_batch_saved"
    graph = plots.get(gid)
    assert graph["nodes"][:2] == v1["nodes"]
    assert graph["routes"][0]["node_ids"] == result["node_ids"]
    assert len(set(result["node_ids"])) == 4 and len(graph["edges"]) == 2
    assert (graph["edges"][1]["from"], graph["edges"][1]["to"], graph["edges"][1]["kind"]) == (
        a,
        result["node_ids"][-1],
        "echo",
    )
    with pytest.raises(ToolRejected, match="plot_conflict"):
        invoke("stage_plot_graph", ctx, args, "different-call")
    with pytest.raises(ToolRejected, match="plot_conflict"):
        invoke("stage_plot_graph", ctx, {**args, "scenes": [{"title": "覆盖"}]}, "add")
    assert plots.get(gid)["revision"] == 2
    review = invoke("request_plot_confirmation", ctx, {"graph_id": gid, "expected_revision": 2}, "review")
    assert review["status"] == "review"
    assert (tmp_path / "chapter.md").read_text(encoding="utf-8") == "灯塔已熄。"


@pytest.mark.parametrize(
    "scene,reason",
    [
        ({"title": "    "}, "title"),
        ({"title": "初见", "id": "author-node"}, "id"),
        ({"title": "初见", "actor_ids": ["x"]}, "actor_ids"),
        ({"title": "初见", "intentional_jump": True}, "intentional_jump"),
        ({"title": "初见", "actors": ["阿兰", "阿兰"]}, "actors"),
        ({"title": "初见", "link": "echo"}, "reason"),
        ({"title": "初见", "reason": "回声", "link": "bad"}, "link"),
        ({"title": "初见", "from_scene": True, "reason": "回声"}, "from_scene"),
        ({"title": "初见", "from_scene": 1, "reason": "无上游"}, "from_scene"),
        ({"title": "初见", "reason": "无上游"}, "reason"),
        ({"title": "初见", "outcome": "重" * 4097}, "outcome"),
    ],
)
def test_bad_scenes_identify_field_before_writing(tmp_path, scene, reason):
    ctx, plots, first = plan(tmp_path)
    with pytest.raises(ToolArgsInvalid, match=reason):
        invoke("stage_plot_graph", ctx, {**first, "scenes": [scene]})
    assert not plots.list_session(ctx.session_id)


def test_missing_and_hidden_names_do_not_bind_or_leak_other_project(tmp_path, monkeypatch):
    ctx, plots, first = plan(tmp_path)
    other = StoryStateStore(tmp_path, project_id="beta")
    other.create_entity(kind="character", name="阿兰")
    ctx.store.create_entity(kind="character", name="阿兰姐")
    ctx.store.create_thread(title="折扇")
    ctx.store.create_thread(title="折扇")

    def attempt(scene, field):
        with pytest.raises(ToolArgsInvalid, match=field) as error:
            invoke("stage_plot_graph", ctx, {**first, "scenes": [{"title": "初见", **scene}]})
        assert not plots.list_session(ctx.session_id)
        return str(error.value)

    missing = attempt({"actors": ["阿兰"]}, "actors")
    attempt({"thread": "折扇"}, "thread")
    actor = ctx.store.create_entity(kind="character", name="阿兰")
    original = ctx.store.record_scope

    def hidden(**kw):
        if kw["record_id"] == actor["id"]:
            return {"allowed": False, "record_type": "entity", "record_id": actor["id"]}
        return original(**kw)

    monkeypatch.setattr(ctx.store, "record_scope", hidden)
    assert attempt({"actors": ["阿兰"]}, "actors") == missing
    assert actor["id"] not in missing


def test_incremental_batch_preserves_other_routes_and_refuses_wrong_turn_or_author_takeover(tmp_path):
    ctx, plots, first = plan(tmp_path)
    from test_story_plot import graph_content

    old = graph_content()
    old["routes"].append({"id": "r2", "title": "备用", "node_ids": ["n1", "n2"]})
    old["edges"][0]["id"] = "e1"
    initial = invoke("stage_plot_graph", ctx, {**first, "content": old})
    gid = initial["graph_id"]
    batch = {"graph_id": gid, "expected_revision": 1, "scenes": [{"title": "入城", "reason": "查到地址"}]}
    with pytest.raises(ToolRejected):
        invoke("stage_plot_graph", replace(ctx, turn_id="other-turn"), batch, "other")
    invoke("stage_plot_graph", ctx, batch, "extend")
    graph = plots.get(gid)
    assert graph["routes"][1] == old["routes"][1]
    assert len(graph["routes"][0]["node_ids"]) == 4
    from backend.story_plot_rules import content_of

    plots.save(gid, expected_revision=2, operation_id="author", content=content_of(graph))
    with pytest.raises(ToolRejected, match="plot_conflict"):
        invoke("stage_plot_graph", ctx, {**batch, "expected_revision": 3}, "after")
    assert plots.get(gid)["status"] == "review"


def test_rejected_later_batch_keeps_earlier_scenes_recoverable(tmp_path):
    ctx, plots, first = plan(tmp_path)
    initial = invoke("stage_plot_graph", ctx, {**first, "scenes": [{"title": "第一场"}]})
    gid = initial["graph_id"]
    args = {
        "graph_id": gid,
        "expected_revision": 1,
        "scenes": [{"title": "第二场", "from_scene": 2, "reason": "未知场次"}],
    }
    with pytest.raises(ToolArgsInvalid, match="from_scene"):
        invoke("stage_plot_graph", ctx, args, "invalid")
    assert plots.get(gid)["revision"] == 1
    assert plots.list_session(ctx.session_id)[0]["status"] == "building"
    assert plots.get(gid)["nodes"][0]["title"] == "第一场"


def test_partial_canvas_summary_links_back_to_the_planning_turn(tmp_path):
    ctx, plots, first = plan(tmp_path)
    invoke("stage_plot_graph", ctx, {**first, "scenes": [{"title": "提灯"}]})
    assert plots.list_session(ctx.session_id)[0]["origin_turn_id"] == ctx.turn_id


def test_full_snapshot_refusal_gives_scene_repair_guidance_without_resolving_a_foreign_id(tmp_path):
    ctx, plots, first = plan(tmp_path)
    from test_story_plot import graph_content

    other = StoryStateStore(tmp_path, project_id="beta")
    invalid = other.create_entity(kind="character", name="不应传回")
    content = graph_content()
    content["nodes"][0]["actor_ids"] = [invalid["id"]]
    with pytest.raises(ToolArgsInvalid, match="actors") as exc:
        invoke("stage_plot_graph", ctx, {**first, "content": content})
    assert "不应传回" not in str(exc.value) and invalid["id"] not in str(exc.value)
    assert not plots.list_session(ctx.session_id)


def test_unavailable_chapter_rejected_before_name_resolution(tmp_path, monkeypatch):
    ctx, plots, first = plan(tmp_path)
    monkeypatch.setattr(ctx.store, "record_scope", lambda **_: {"allowed": False})
    with pytest.raises(ToolRejected, match="plot_not_found"):
        invoke("stage_plot_graph", ctx, {**first, "scenes": [{"title": "归来", "actors": ["未建档"]}]})
    assert plots.list_session(ctx.session_id) == []
