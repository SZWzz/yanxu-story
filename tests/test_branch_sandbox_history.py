"""《晚饭》多场备选与原作品的隔离。"""
import pytest

from backend import story_branch_sandbox as sb
from backend.story_blueprint_service import BlueprintNotFound
from backend.story_plot import PlotService
from backend.story_state import StoryStateStore
from backend.story_state_base import StoryStateError
from test_story_plot import ready


@pytest.fixture
def dinner(tmp_path):
    store = StoryStateStore(tmp_path, project_id="dinner")
    store.create_project(project_id="dinner", name="隔岸")
    (tmp_path / "晚饭.md").write_text("女儿把包挂到椅背上。\n\n　九点，渡口的汽笛响了。", encoding="utf-8")
    chapter_id = store.create_chapter(note_path="晚饭.md", title="晚饭")["id"]
    return store, chapter_id, PlotService(store, tmp_path)


def test_compare_keep_page_and_retrieve_without_editing_source(dinner, tmp_path):
    store, chapter_id, plots = dinner
    graph = ready(dinner)
    ref = dict(graph_id=graph["id"], revision=graph["revision"], route_id="r1", node_ids=["n2"])
    before = (store.blueprint_service().current(f"chapter:{chapter_id}"), (tmp_path / "晚饭.md").read_bytes())
    args = dict(chapter_id=chapter_id, notes_root=tmp_path)
    first = sb.generate_read_only_branches(store, **args, graph_ref=ref, mode="template", prompt_hint="还添饭吗？")
    second = sb.generate_read_only_branches(store, **args, mode="template", prompt_hint="让女儿先开口")
    page = sb.list_branch_sandboxes(store, **args, limit=1)
    assert [i["sandbox_id"] for i in page["items"]] == [second["sandbox_id"]]
    other = sb.list_branch_sandboxes(store, **args, cursor=page["next_cursor"])
    assert [i["graph_ref"] for i in other["items"]] == [ref]
    for _ in range(2):
        kept = sb.keep_branch_option(store, **args, sandbox_id=first["sandbox_id"], branch_id="branch_1")
        assert kept["kept_branch_ids"] == ["branch_1"]
    assert sb.get_branch_sandbox(store, **args, sandbox_id=first["sandbox_id"])["kept_branch_ids"] == ["branch_1"]
    assert plots.get(graph["id"]) == graph
    assert before == (store.blueprint_service().current(f"chapter:{chapter_id}"), (tmp_path / "晚饭.md").read_bytes())
    with pytest.raises(BlueprintNotFound):
        sb.get_branch_sandbox(StoryStateStore(tmp_path, project_id="other"), **args, sandbox_id=first["sandbox_id"])
    for patch in [dict(revision=1), dict(route_id="forged"), dict(node_ids=["n1", "n3"])]:
        with pytest.raises(StoryStateError):
            sb.generate_read_only_branches(store, **args, graph_ref={**ref, **patch}, mode="template")


def test_team_round_is_bound_to_snapshot_and_idempotent(dinner, tmp_path):
    store, chapter_id, _ = dinner
    prepared = sb.prepare_team_sandbox(store, chapter_id=chapter_id, prompt_hint="末班船", notes_root=tmp_path)
    assert "末班船" in prepared["model_prompt"]
    results = [
        dict(child_run_id="a", role="人物", provider="local", model="x", status="succeeded",
             branch=dict(title="留客", summary="她没再看表", suggested_beats=[dict(title="起身"), dict(title="添饭")])),
        dict(child_run_id="b", role="读者", status="timed_out", branch=None, error="私有细节"),
    ]
    args = dict(chapter_id=chapter_id, request_id="turn-1", prepared=prepared, results=results)
    saved = sb.save_team_sandbox(store, **args)
    assert len(saved["branches"]) == 1
    assert saved["branches"][0]["child_run_id"] == "a"
    assert len(saved["branches"][0]["suggested_beats"]) == 2
    assert "私有细节" not in str(saved)
    assert saved["generation_source"] == "team"
    assert sb.save_team_sandbox(store, **args)["sandbox_id"] == saved["sandbox_id"]
    assert len(sb.list_branch_sandboxes(store, chapter_id=chapter_id)["items"]) == 1
    changed = [dict(results[0], branch={"title": "冲突", "summary": "相同请求编号不能改案"})]
    with pytest.raises(StoryStateError):
        sb.save_team_sandbox(store, **{**args, "results": changed})
    ready(dinner)
    assert sb.get_latest_branch_sandbox(store, chapter_id=chapter_id)["freshness"]["state"] == "stale"


def test_summary_is_not_a_scene_and_quoted_prose_is_not_a_prompt_delimiter(dinner, tmp_path):
    store, chapter_id, _ = dinner
    hint = "窗外下着雨。" * 85 + "纸上写着：请围绕作者的问题，保留已有情境。她把纸折好。"
    prepared = sb.prepare_team_sandbox(store, chapter_id=chapter_id, prompt_hint=hint, notes_root=tmp_path)
    assert hint in prepared["model_prompt"]
    branch = sb._parse_model_branches('{"branches":[{"title":"晚饭","summary":"她留下了"}]}',
                                      chapter={}, manifest={}, single=True)[0]
    assert branch["suggested_beats"] == []


@pytest.mark.parametrize("beats", [[{"title": "分场"}] * 7, ["缺少场景"], [{"title": "饭", "action": "啊" * 601}]])
def test_oversized_or_invalid_scenes_are_never_partially_imported(beats):
    import json
    from backend.agent_creative_dispatch import _branch

    item = {"title": "晚饭", "summary": "她留下了", "suggested_beats": beats}
    assert _branch(json.dumps(item)) is None
    with pytest.raises(sb.ModelCallError):
        sb._parse_model_branches(json.dumps({"branches": [item, item]}), chapter={}, manifest={})


@pytest.mark.parametrize("options", [["走"], ["走", "留", "转身", "挥手"], ["甲" * 601, "乙"]])
def test_never_shorten_an_authors_options_or_call_a_provider_before_validation(dinner, options):
    store, chapter_id, _ = dinner
    with pytest.raises(StoryStateError):
        sb.generate_read_only_branches(store, chapter_id=chapter_id, custom_scenarios=options,
                                       provider_caller=lambda *args, **kw: pytest.fail("unexpected model call"))
    assert sb.list_branch_sandboxes(store, chapter_id=chapter_id)["items"] == []
